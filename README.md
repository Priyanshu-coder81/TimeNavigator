# TimeNavigator

Semantic search for YouTube videos. Ask a question about the video you are watching, and the extension jumps playback to the most relevant moment.

TimeNavigator is a Chrome extension (Manifest V3) plus a FastAPI backend. The backend fetches the video transcript, embeds it with a sentence-transformer model, stores vectors in Redis, and returns the closest timestamp for your query.

---

## Features

- **Natural-language questions** — type what you are looking for instead of scrubbing the timeline
- **Automatic seek** — the content script finds the YouTube `<video>` element and jumps to the best match
- **Transcript chunking** — captions are grouped into 30-second windows with a 5-second overlap so answers land in context
- **Vector search** — Redis (RediSearch) stores 384-dimensional embeddings and ranks results with cosine KNN
- **Per-video cache** — embeddings expire after 1 hour so repeat questions on the same video are faster
- **Works on watch pages** — the popup reads the active tab URL and extracts the YouTube video ID

---

## How it works

```
YouTube tab  →  Extension popup  →  FastAPI  →  Redis vector index
                     ↑                              ↓
                     └── content script seeks video ←┘
```

1. You open a YouTube watch page and click the extension.
2. You type a question (for example, *“when do they explain Redis?”*).
3. The popup sends `{ url, query }` to `POST /get-time-stamp`.
4. The backend extracts the 11-character video ID from the URL.
5. If that video is not already in Redis, it:
   - fetches the transcript with `youtube-transcript-api`
   - groups lines into 30s blocks (5s overlap)
   - embeds each block with `all-MiniLM-L6-v2`
   - writes hashes under `video:{video_id}:chunk:{i}`
6. The query is embedded the same way and searched with KNN (top 2, cosine distance).
7. The popup takes the best hit, adds 5 seconds to `start` (so playback is inside the block, not on the edge), and messages the content script.
8. `content.js` sets `video.currentTime` and plays.

---

## Tech stack

| Layer | Stack |
| --- | --- |
| Extension UI | React 19, Vite 7 |
| Extension runtime | Chrome Manifest V3, content script |
| API | FastAPI, Uvicorn, Pydantic |
| ML | Sentence Transformers (`all-MiniLM-L6-v2`), NumPy |
| Transcripts | `youtube-transcript-api` |
| Vector store | Redis + RediSearch (`FLAT`, `FLOAT32`, dim `384`, `COSINE`) |

---

## Project structure

```
TimeNavigator/
├── Backend/
│   ├── app/
│   │   ├── main.py          # FastAPI app, transcript grouping, Redis search
│   │   └── models.py        # TimestampRequest { url, query }
│   ├── config.py            # Redis settings from .env
│   └── requirements.txt
└── Frontend/
    ├── public/
    │   ├── manifest.json    # MV3 extension manifest
    │   └── content.js       # Seeks the YouTube video element
    ├── src/
    │   ├── App.jsx          # Popup: query input + API + seek message
    │   ├── App.css
    │   └── main.jsx
    ├── index.html
    └── package.json
```

---

## Prerequisites

- **Node.js** 18+ and npm
- **Python** 3.10+
- **Redis with RediSearch** — local [Redis Stack](https://redis.io/docs/latest/operate/oss_and_stack/install/install-stack/) or a Redis Cloud database with the Search and Query module
- **Google Chrome** (or another Chromium browser that loads unpacked MV3 extensions)

The first backend start downloads `all-MiniLM-L6-v2` from Hugging Face. That can take a minute and needs network access.

---

## Setup

### 1. Backend

```bash
cd Backend
python -m venv .venv

# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

Create `Backend/.env` (this file is gitignored):

```env
REDIS_HOST=localhost
REDIS_PORT=6379
REDIS_USERNAME=
REDIS_PASSWORD=
```

For Redis Cloud, use the host, port, username, and password from the database overview.

Start the API from the `Backend` directory so `config.py` can find `.env`:

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health check: [http://127.0.0.1:8000/](http://127.0.0.1:8000/) should return `{ "message": "Server is running" }`.

On startup the server:

- loads the sentence-transformer model
- pings Redis
- creates the `transcript_idx` index if it does not exist

### 2. Frontend (extension)

```bash
cd Frontend
npm install
```

`Frontend/.env` should point at the API:

```env
BACKEND_URL=http://127.0.0.1:8000/get-time-stamp
```

Build the popup (for a production-style load) or run Vite during development:

```bash
npm run dev      # Vite dev server
npm run build    # output in Frontend/dist
```

The popup currently reads `process.env.BACKEND_URL`. If you use Vite’s default env handling, expose the URL as `VITE_BACKEND_URL` and read `import.meta.env.VITE_BACKEND_URL`, or inject `process.env` in `vite.config.js`.

---

## Load the extension in Chrome

1. Open `chrome://extensions`.
2. Turn on **Developer mode**.
3. Click **Load unpacked**.
4. Select the `Frontend` folder (or `Frontend/dist` after `npm run build`, as long as `manifest.json` and `content.js` are included).
5. Pin **YT Semantic Search** from the extensions menu.

The content script only injects on `https://www.youtube.com/*`. If you load the extension after the tab is already open, reload the YouTube tab once so `content.js` is injected.

---

## Usage

1. Start the backend and make sure Redis is reachable.
2. Open a YouTube **watch** URL (`https://www.youtube.com/watch?v=...`).
3. Click the extension icon.
4. Type a question and press Enter or the search button.
5. Status text shows progress: analyzing → jumping → done (or an error).

The video must have captions (auto-generated or uploaded). If there is no transcript, the API cannot embed or search.

---

## API

Base URL: `http://127.0.0.1:8000`

### `GET /`

Liveness check.

```json
{ "message": "Server is running" }
```

### `GET /transcript?url={youtube_url}`

Fetches captions and returns 30-second grouped blocks.

```json
[
  { "start": 0.0, "end": 30.0, "text": "..." },
  { "start": 25.0, "end": 55.0, "text": "..." }
]
```

Invalid URLs return `{ "Error": "Invalid URL" }`. Transcript failures return `{ "Error": "<reason>" }`.

### `POST /get-time-stamp`

Body:

```json
{
  "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
  "query": "when does the chorus start"
}
```

Response:

```json
{
  "result": [
    {
      "start": "45.0",
      "end": "75.0",
      "text": "...matching caption text...",
      "score": "0.21"
    }
  ]
}
```

`score` is cosine **distance** from RediSearch (lower is closer). The popup uses `result[0].start + 5` as the seek time.

---

## Embedding and search details

| Setting | Value |
| --- | --- |
| Model | `sentence-transformers/all-MiniLM-L6-v2` |
| Vector size | 384 |
| Index name | `transcript_idx` |
| Key prefix | `video:` |
| Index fields | `video_id` (TAG), `start` / `end` (NUMERIC), `text` (TEXT), `vector` (FLAT / FLOAT32 / COSINE) |
| Chunk window | 30 seconds |
| Chunk overlap | 5 seconds |
| Key TTL | 3600 seconds |
| KNN `K` | 2 |

Video IDs are parsed with `(?:v=|\/)([0-9A-Za-z_-]{11})`, which covers standard watch URLs and several share formats.

---

## Configuration

| Variable | Where | Purpose |
| --- | --- | --- |
| `REDIS_HOST` | `Backend/.env` | Redis hostname |
| `REDIS_PORT` | `Backend/.env` | Redis port |
| `REDIS_USERNAME` | `Backend/.env` | Redis ACL user (empty for default local) |
| `REDIS_PASSWORD` | `Backend/.env` | Redis password |
| `BACKEND_URL` | `Frontend/.env` | Full URL the popup POSTs to |

CORS is currently open (`allow_origins=["*"]`) for local development. Restrict this to your extension ID before any public deploy.

---

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| `Error: Not a YouTube video.` | The active tab is not a watch page with a `v=` parameter (home, Shorts, or a playlist-only URL). |
| `Could not establish connection` / reload hint | The YouTube tab was open before the extension loaded. Refresh the tab. |
| `Video element not found` | YouTube has not mounted `<video>` yet, or you are not on a playback page. |
| `No answer found.` | No captions, empty Redis result, or the query does not match the transcript. |
| Redis connection failed on startup | Host/port/auth in `Backend/.env`, and RediSearch must be available (`FT.CREATE` / `FT.SEARCH`). |
| First request is slow | Cold embed: transcript fetch + encoding every chunk. Later queries on the same video hit the 1-hour cache. |
| Model download / CUDA warnings | The model runs on CPU by default. A GPU is optional. |

---

## Development notes

- Popup UI is a 300px-wide React app (`Frontend/src/App.jsx`).
- `content.js` listens for `{ action: "SEEK_VIDEO", timestamp }` and replies with success or error.
- Manifest permissions: `activeTab`, `scripting`. Matches: `https://www.youtube.com/*`.
- Backend lifespan loads the ML model once. Do not instantiate a new `SentenceTransformer` per request in production (there is a leftover `queryToVector` helper that still does this; the live path uses the global `ml_model`).

```bash
cd Frontend
npm run lint
```

---

## License

Private project. Add a license file if you intend to share or publish the extension.
