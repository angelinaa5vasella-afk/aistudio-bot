from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RoomStatus = Literal["waiting", "ready_to_start", "in_progress"]


class UserPayload(BaseModel):
    telegram_user_id: int = Field(..., description="Telegram user id")
    username: str | None = None
    display_name: str


class CreateRoomRequest(UserPayload):
    pass


class JoinRoomRequest(UserPayload):
    pass


class ReadyRequest(UserPayload):
    ready: bool = True


class PlayerResponse(BaseModel):
    telegram_user_id: int
    username: str | None = None
    display_name: str
    is_ready: bool


class RoomResponse(BaseModel):
    code: str
    status: RoomStatus
    players: list[PlayerResponse]
    can_start: bool


class RoomsListResponse(BaseModel):
    rooms: list[RoomResponse]
