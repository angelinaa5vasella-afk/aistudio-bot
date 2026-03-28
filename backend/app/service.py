from __future__ import annotations

import random
import string
from datetime import datetime, timezone

from fastapi import HTTPException

from .database import get_connection


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_room_code() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(random.choices(alphabet, k=6))


class RoomService:
    def __init__(self, db_path: str):
        self.db_path = db_path

    def _load_room(self, code: str):
        with get_connection(self.db_path) as conn:
            room = conn.execute("SELECT * FROM rooms WHERE code = ?", (code,)).fetchone()
            if not room:
                raise HTTPException(status_code=404, detail="Комната не найдена")

            players = conn.execute(
                """
                SELECT telegram_user_id, username, display_name, is_ready
                FROM room_players
                WHERE room_id = ?
                ORDER BY joined_at ASC
                """,
                (room["id"],),
            ).fetchall()

        players_data = [
            {
                "telegram_user_id": p["telegram_user_id"],
                "username": p["username"],
                "display_name": p["display_name"],
                "is_ready": bool(p["is_ready"]),
            }
            for p in players
        ]
        can_start = len(players_data) == 2 and all(player["is_ready"] for player in players_data)
        return {
            "id": room["id"],
            "code": room["code"],
            "status": room["status"],
            "players": players_data,
            "can_start": can_start,
        }

    def list_rooms(self) -> dict:
        with get_connection(self.db_path) as conn:
            rooms = conn.execute(
                "SELECT code FROM rooms WHERE status != 'in_progress' ORDER BY created_at DESC"
            ).fetchall()

        return {"rooms": [self._to_public_room(r["code"]) for r in rooms]}

    def _to_public_room(self, code: str) -> dict:
        room = self._load_room(code)
        room.pop("id", None)
        return room

    def create_room(self, user: dict) -> dict:
        now = _utc_now()
        for _ in range(10):
            code = _new_room_code()
            try:
                with get_connection(self.db_path) as conn:
                    cursor = conn.execute(
                        """
                        INSERT INTO rooms (code, status, created_by, created_at, updated_at)
                        VALUES (?, 'waiting', ?, ?, ?)
                        """,
                        (code, user["telegram_user_id"], now, now),
                    )
                    room_id = cursor.lastrowid
                    conn.execute(
                        """
                        INSERT INTO room_players (room_id, telegram_user_id, username, display_name, is_ready, joined_at)
                        VALUES (?, ?, ?, ?, 0, ?)
                        """,
                        (
                            room_id,
                            user["telegram_user_id"],
                            user.get("username"),
                            user["display_name"],
                            now,
                        ),
                    )
                    conn.commit()
                return self._to_public_room(code)
            except Exception:
                continue
        raise HTTPException(status_code=500, detail="Не удалось создать комнату")

    def join_room(self, code: str, user: dict) -> dict:
        with get_connection(self.db_path) as conn:
            room = conn.execute("SELECT * FROM rooms WHERE code = ?", (code,)).fetchone()
            if not room:
                raise HTTPException(status_code=404, detail="Комната не найдена")
            if room["status"] == "in_progress":
                raise HTTPException(status_code=400, detail="Игра уже началась")

            players = conn.execute(
                "SELECT * FROM room_players WHERE room_id = ?",
                (room["id"],),
            ).fetchall()

            already_in_room = any(p["telegram_user_id"] == user["telegram_user_id"] for p in players)
            if not already_in_room and len(players) >= 2:
                raise HTTPException(status_code=400, detail="Стол уже заполнен")

            if not already_in_room:
                conn.execute(
                    """
                    INSERT INTO room_players (room_id, telegram_user_id, username, display_name, is_ready, joined_at)
                    VALUES (?, ?, ?, ?, 0, ?)
                    """,
                    (
                        room["id"],
                        user["telegram_user_id"],
                        user.get("username"),
                        user["display_name"],
                        _utc_now(),
                    ),
                )

            players_count = conn.execute(
                "SELECT COUNT(*) AS count FROM room_players WHERE room_id = ?",
                (room["id"],),
            ).fetchone()["count"]

            new_status = "ready_to_start" if players_count == 2 else "waiting"
            conn.execute(
                "UPDATE rooms SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, _utc_now(), room["id"]),
            )
            conn.commit()

        return self._to_public_room(code)

    def set_player_ready(self, code: str, user_id: int, ready: bool) -> dict:
        with get_connection(self.db_path) as conn:
            room = conn.execute("SELECT * FROM rooms WHERE code = ?", (code,)).fetchone()
            if not room:
                raise HTTPException(status_code=404, detail="Комната не найдена")

            result = conn.execute(
                """
                UPDATE room_players
                SET is_ready = ?
                WHERE room_id = ? AND telegram_user_id = ?
                """,
                (1 if ready else 0, room["id"], user_id),
            )
            if result.rowcount == 0:
                raise HTTPException(status_code=404, detail="Игрок не найден в комнате")

            players = conn.execute(
                "SELECT is_ready FROM room_players WHERE room_id = ?",
                (room["id"],),
            ).fetchall()
            all_ready = len(players) == 2 and all(bool(p["is_ready"]) for p in players)
            status = "ready_to_start" if len(players) == 2 else "waiting"
            if room["status"] == "in_progress":
                status = "in_progress"
            conn.execute(
                "UPDATE rooms SET status = ?, updated_at = ? WHERE id = ?",
                (status, _utc_now(), room["id"]),
            )
            conn.commit()

        room_public = self._to_public_room(code)
        room_public["can_start"] = all_ready
        return room_public

    def start_room(self, code: str, user_id: int) -> dict:
        with get_connection(self.db_path) as conn:
            room = conn.execute("SELECT * FROM rooms WHERE code = ?", (code,)).fetchone()
            if not room:
                raise HTTPException(status_code=404, detail="Комната не найдена")

            players = conn.execute(
                "SELECT telegram_user_id, is_ready FROM room_players WHERE room_id = ?",
                (room["id"],),
            ).fetchall()

            if len(players) != 2:
                raise HTTPException(status_code=400, detail="Нужно 2 игрока для старта")
            if user_id not in {p["telegram_user_id"] for p in players}:
                raise HTTPException(status_code=403, detail="Только игрок за столом может начать")
            if not all(bool(p["is_ready"]) for p in players):
                raise HTTPException(status_code=400, detail="Оба игрока должны быть готовы")

            conn.execute(
                "UPDATE rooms SET status = 'in_progress', updated_at = ? WHERE id = ?",
                (_utc_now(), room["id"]),
            )
            conn.commit()

        return self._to_public_room(code)

    def get_room(self, code: str) -> dict:
        return self._to_public_room(code)
