from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import init_db
from .models import (
    CreateRoomRequest,
    JoinRoomRequest,
    ReadyRequest,
    RoomResponse,
    RoomsListResponse,
)
from .service import RoomService

DB_PATH = os.getenv("DB_PATH", "backend/poker_mvp.db")
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")

init_db(DB_PATH)
service = RoomService(DB_PATH)

app = FastAPI(title="Poker Mini App API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN, "https://web.telegram.org"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/rooms", response_model=RoomsListResponse)
def list_rooms() -> dict:
    return service.list_rooms()


@app.post("/rooms", response_model=RoomResponse)
def create_room(payload: CreateRoomRequest) -> dict:
    return service.create_room(payload.model_dump())


@app.get("/rooms/{code}", response_model=RoomResponse)
def get_room(code: str) -> dict:
    return service.get_room(code.upper())


@app.post("/rooms/{code}/join", response_model=RoomResponse)
def join_room(code: str, payload: JoinRoomRequest) -> dict:
    return service.join_room(code.upper(), payload.model_dump())


@app.post("/rooms/{code}/ready", response_model=RoomResponse)
def set_ready(code: str, payload: ReadyRequest) -> dict:
    return service.set_player_ready(code.upper(), payload.telegram_user_id, payload.ready)


@app.post("/rooms/{code}/start", response_model=RoomResponse)
def start_room(code: str, payload: JoinRoomRequest) -> dict:
    return service.start_room(code.upper(), payload.telegram_user_id)
