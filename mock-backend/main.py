from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

app = FastAPI()

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Server has started!")
    yield

app = FastAPI(lifespan=lifespan)

@app.post("/api/ingest")
async def ingest(payload: dict[str, Any]):
    events: list[Any] = payload.get("events", [])
    count = len(events)
    print(f"Received {count} events")
    return {"status": "ok", "received": count}