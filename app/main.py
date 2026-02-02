from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from youtube_transcript_api import YouTubeTranscriptApi
import re   

app = FastAPI()
ytt_api = YouTubeTranscriptApi()

origins = [
    "*",  # For development, allow all. In production, replace with Extension ID.
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# extract videoId from url
def extract_video_id(url : str):
    # Regex pattern to match various YouTube URL formats
    regex = r"(?:v=|\/)([0-9A-Za-z_-]{11}).*"
    match = re.search(regex, url)
    if match:
        return match.group(1)
    return None


# fetch transcript
def fetch_transcript(video_id : str):
    try:
        transcript = ytt_api.fetch(video_id)
        print(transcript)
        return transcript
    except Exception as e:
        return {"Error" : str(e)}



# healt check
@app.get('/')
def health_check():
    print("Everything is fine")
    return {"Message" : "All thing perfect"}



# group transcript into 60s blocks with 10s overlap
def group_transcript_blocks(transcript):
    if not transcript:
        return []
    
    # Try to convert to list if not already (e.g. if it's an iterator or custom object)
    if not isinstance(transcript, list):
        try:
            transcript = list(transcript)
        except Exception as e:
            print(f"Error converting transcript to list: {e}")
            return transcript

    if isinstance(transcript, dict):
         return transcript

    grouped_blocks = []
    duration = 60
    overlap = 10
    step = duration - overlap
    
    try:
        last_segment = transcript[-1]
        # Handle dict or object
        if isinstance(last_segment, dict):
            total_duration = last_segment['start'] + last_segment['duration']
        else:
            total_duration = last_segment.start + last_segment.duration
    except (KeyError, IndexError, TypeError, AttributeError):
        print(f"Error accessing last segment or duration. Transcript type elements: {type(transcript[0]) if transcript else 'Empty'}")
        return []

    current_time = 0.0
    while current_time < total_duration:
        end_time = current_time + duration
        block_text = []
        for segment in transcript:
            try:
                if isinstance(segment, dict):
                    seg_start = segment['start']
                    seg_text = segment['text']
                else:
                    seg_start = segment.start
                    seg_text = segment.text
                
                if current_time <= seg_start < end_time:
                    block_text.append(seg_text)
            except (KeyError, TypeError, AttributeError):
                continue
        
        if block_text:
            grouped_blocks.append({
                "start": current_time,
                "end": end_time,
                "text": " ".join(block_text).replace('\n', ' ')
            })
        current_time += step
        
    return grouped_blocks


# fetch transcript from url
@app.get('/transcript')
def fetch_transcript_from_url(url:str):
    video_id = extract_video_id(url)
    if video_id:
        transcript = fetch_transcript(video_id)
        print(f"DEBUG: Transcript type: {type(transcript)}")
        if isinstance(transcript, dict) and "Error" in transcript:
            return transcript
        return group_transcript_blocks(transcript)
    return {"Error" : "Invalid URL"}




# \n is coming in transcript mean next line


