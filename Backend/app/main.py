from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from youtube_transcript_api import YouTubeTranscriptApi
import re   
from sentence_transformers import SentenceTransformer
import redis
from contextlib import asynccontextmanager
from config import settings
import numpy as np
from .models import TimestampRequest
from redis.commands.search.field import TextField, VectorField, NumericField, TagField
from redis.commands.search.index_definition import IndexDefinition, IndexType
from redis.commands.search.query import Query

INDEX_NAME = "transcript_idx"
VECTOR_DIM = 384


ml_model = None
redis_client = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    # STARTUP LOGIC
    print(" Starting up: Loading ML Model and Connecting to Redis...")
    
    global ml_model, redis_client
    
    # 1. Load the heavy ML model once
    try:
        ml_model = SentenceTransformer('all-MiniLM-L6-v2')
        print(" ML Model Loaded!")
    except Exception as e:
        print(f"Error loading ML model: {e}")
    
    # 2. Connect to Redis
    redis_client = redis.Redis(host=settings.REDIS_HOST, port=settings.REDIS_PORT, username=settings.REDIS_USERNAME, password=settings.REDIS_PASSWORD, decode_responses=True)
    
    # Check if Redis is actually alive
    try:
        redis_client.ping()
        print(" Redis Connected!")
        
        # Create Index
        try:
            redis_client.ft(INDEX_NAME).info()
            print(" Index already exists!")
        except Exception:
            print(" Creating Index...")
            schema = (
                TagField("video_id"),
                NumericField("start"),
                NumericField("end"),
                TextField("text"),
                VectorField("vector", "FLAT", {"TYPE": "FLOAT32", "DIM": VECTOR_DIM, "DISTANCE_METRIC": "COSINE"}),
            )
            redis_client.ft(INDEX_NAME).create_index(
                schema,
                definition=IndexDefinition(prefix=["video:"], index_type=IndexType.HASH)
            )
            print(" Index Created!")
            
    except redis.ConnectionError:   
        print(" Redis Connection Failed!")

    yield  # The application runs while looking at this yield

    # SHUTDOWN LOGIC
    print(" Shutting down: Closing connections...")
    redis_client.close()


# DECORATOR: lifespan
app = FastAPI(lifespan=lifespan)

# DECORATOR: ytt_api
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

def get_redis():
    if redis_client is None:
        raise HTTPException(status_code=500, detail="Redis not initialized")
    return redis_client

def get_ml_model():
    if ml_model is None:
        raise HTTPException(status_code=500, detail="ML model not initialized")
    return ml_model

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
        # print(transcript)
        return transcript
    except Exception as e:
        return {"Error" : str(e)}



# healt check
@app.get('/')
def health_check():
    print("Everything is fine")
    return {"message": "Server is running"}



# group transcript into 30s blocks with 5s overlap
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
    duration = 30
    overlap = 5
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

# Convert user Query to vector Embeddings
def queryToVector(query: str):
    model = SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')
    embeddings = model.encode(query)
    return embeddings


# fetch transcript from url
@app.get('/transcript')
def fetch_transcript_from_url(url:str):
    video_id = extract_video_id(url)
    if video_id:
        transcript = fetch_transcript(video_id)
        #print(f"DEBUG: Transcript type: {type(transcript)}")
        if isinstance(transcript, dict) and "Error" in transcript:
            return transcript
        return group_transcript_blocks(transcript)
    return {"Error" : "Invalid URL"}



def embed_into_redis(url:str):
    video_id = extract_video_id(url)
    if not video_id:
        return
        
    transcript = fetch_transcript_from_url(url)
    
    # Check if transcript is a list (valid) or dict (error)
    if not isinstance(transcript, list):
        print(f"Aborting embedding: {transcript}")
        return

    model = get_ml_model()
    pipeline = redis_client.pipeline()
    
    for i, chunk in enumerate(transcript):
        key = f"video:{video_id}:chunk:{i}"
        emb = model.encode(chunk['text']).astype(np.float32).tobytes()
        
        pipeline.hset(
            key,
            mapping={
                "video_id": video_id,
                "start": chunk['start'],
                "end": chunk['end'],
                "text": chunk['text'],
                "vector": emb
            }
        )
        # expire in 1 hour
        pipeline.expire(key, 3600)
        
    pipeline.execute()
    print("Transcript embedded into Redis")
    return

# GET TIMESTAMP
# 1.fetch transcript -> fetch_transcript_from_url
# 2. Check if transhcript is present or not in Redis
    # if not pesent -> 
        # get the chuncks of  transcript
        # Embed into vector in Redis [ "video{video_id}"]
# 3. Embed the user Query 
# 4. Perform Cosine Similarity [vsim()]
# 5. Output the url+timestamp [the whole url which can be copy pasted]


   
@app.post('/get-time-stamp')
def get_time_stamp(data : TimestampRequest):
    url = data.url
    query = data.query
    redis_client = get_redis()
    video_id = extract_video_id(url)
    model = get_ml_model()  

    
    query_vector = model.encode(query).astype(np.float32).tobytes()
    
    # Constructing the query:
    # Use $video_id parameter for safety against special characters
    q_str = "(@video_id:{$video_id})=>[KNN 2 @vector $query_vector AS vector_score]"
    
    print(f"DEBUG: Query String: {q_str}")
    print(f"DEBUG: Video ID: {video_id}")
    
    q = Query(q_str)\
        .sort_by("vector_score")\
        .return_fields("start", "end", "text", "vector_score")\
        .dialect(2)
        
    query_params = {
        "query_vector": query_vector,
        "video_id": video_id 
    }
        
    try:
        res = redis_client.ft(INDEX_NAME).search(q, query_params=query_params)
    except Exception as e:
        print(f"Search error (index might not exist or empty): {e}")
        res = None

    if not res or res.total == 0:
        print("Transcript not found in Redis, embedding...")
        embed_into_redis(url)
        # Search again
        res = redis_client.ft(INDEX_NAME).search(q, query_params=query_params)

    results = []
    if res:
        for doc in res.docs:
            results.append({
                "start": doc.start,
                "end": doc.end,
                "text": doc.text,
                "score": doc.vector_score
            })

    return {"result" : results}
    
    