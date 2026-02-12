# models.py
from pydantic import BaseModel

class TimestampRequest(BaseModel):
    url: str
    query: str