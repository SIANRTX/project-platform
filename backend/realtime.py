from __future__ import annotations

import json
import re
import secrets
import time
import os
import hmac
import hashlib
import base64
from datetime import timedelta

from livekit import api as livekit_api
from datetime import datetime, timezone
from typing import Any

from fastapi import Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, select, text
from sqlalchemy.orm import Mapped, Session, mapped_column

from main import (
    ALLOWED_ORIGINS,
    Base,
    SECRET_KEY,
    SessionLocal,
    User,
    app,
    current_user,
    engine,
    get_db,
)

CODE_PATTERN = re.compile(r"^[A-Z0-9]{5,10}$")
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LiveRoom(Base):
    __tablename__ = "live_rooms"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(100))
    host_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="live", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RoomMember(Base):
    __tablename__ = "room_members"
    __table_args__ = (UniqueConstraint("room_id", "user_id", name="uq_room_member"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("live_rooms.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    display_name: Mapped[str] = mapped_column(String(60))
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RoomBoard(Base):
    __tablename__ = "room_boards"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("live_rooms.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(60), default="تخته ۱")
    strokes: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RoomMessage(Base):
    __tablename__ = "room_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    room_id: Mapped[int] = mapped_column(ForeignKey("live_rooms.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(60))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


Base.metadata.create_all(bind=engine)


class RoomCreate(BaseModel):
    title: str = Field(min_length=2, max_length=100)


class BoardCreate(BaseModel):
    title: str = Field(default="تخته جدید", min_length=1, max_length=60)


class BoardUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=60)
    strokes: list[dict[str, Any]] | None = None


class BoardBatchCreate(BaseModel):
    count: int = Field(ge=1)
    title_prefix: str = Field(default="صفحه", min_length=1, max_length=48)


def room_json(room: LiveRoom, db: Session, include_details: bool = False) -> dict[str, Any]:
    members = db.scalars(select(RoomMember).where(RoomMember.room_id == room.id)).all()
    result: dict[str, Any] = {
        "id": room.id,
        "code": room.code,
        "title": room.title,
        "host_id": room.host_id,
        "status": room.status,
        "created_at": room.created_at.isoformat(),
        "members": [{"id": m.user_id, "name": m.display_name} for m in members],
    }
    if include_details:
        boards = db.scalars(select(RoomBoard).where(RoomBoard.room_id == room.id).order_by(RoomBoard.created_at)).all()
        messages = db.scalars(select(RoomMessage).where(RoomMessage.room_id == room.id).order_by(RoomMessage.created_at.desc()).limit(100)).all()
        result["boards"] = [board_json(b, include_strokes=False) for b in reversed(boards)]
        result["messages"] = [message_json(m) for m in reversed(messages)]
    return result


def board_json(board: RoomBoard, include_strokes: bool = True) -> dict[str, Any]:
    result = {
        "id": board.id,
        "title": board.title,
        "created_at": board.created_at.isoformat(),
        "updated_at": board.updated_at.isoformat(),
        "stroke_count": len(board.strokes or []),
    }
    if include_strokes:
        result["strokes"] = board.strokes or []
    return result


def message_json(message: RoomMessage) -> dict[str, Any]:
    return {
        "id": message.id,
        "author": message.author,
        "text": message.body,
        "created_at": message.created_at.isoformat(),
    }


def require_room_member(db: Session, code: str, user: User) -> tuple[LiveRoom, RoomMember]:
    if not CODE_PATTERN.fullmatch(code.upper()):
        raise HTTPException(404, "اتاق پیدا نشد.")
    room = db.scalar(select(LiveRoom).where(LiveRoom.code == code.upper()))
    if not room:
        raise HTTPException(404, "اتاق پیدا نشد.")
    member = db.scalar(select(RoomMember).where(RoomMember.room_id == room.id, RoomMember.user_id == user.id))
    if not member:
        raise HTTPException(403, "ابتدا با کد اتاق وارد کلاس شو.")
    if room.status != "live":
        raise HTTPException(410, "این کلاس پایان یافته است.")
    return room, member


def clean_strokes(value: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clean: list[dict[str, Any]] = []
    total_points = 0

    def with_object_meta(item: dict[str, Any], raw: dict[str, Any]) -> dict[str, Any]:
        group_id = raw.get("groupId")
        if isinstance(group_id, str) and group_id.startswith("group-"):
            item["groupId"] = group_id[:48]
        if "visible" in raw:
            item["visible"] = bool(raw.get("visible"))
        if "locked" in raw:
            item["locked"] = bool(raw.get("locked"))
        return item

    def normalized_points(raw_points: Any) -> list[dict[str, float]]:
        nonlocal total_points
        if not isinstance(raw_points, list):
            return []
        points: list[dict[str, float]] = []
        for point in raw_points:
            if not isinstance(point, dict):
                continue
            try:
                x, y = float(point.get("x")), float(point.get("y"))
            except (TypeError, ValueError):
                continue
            if 0 <= x <= 1 and 0 <= y <= 1:
                points.append({"x": x, "y": y})
        total_points += len(points)
        if total_points > 250000:
            raise HTTPException(413, "داده‌های ترسیم این صفحه بیش از ظرفیت مجاز است.")
        return points

    for raw in value:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("type") or "")
        color = raw.get("color", "#202124")
        if not isinstance(color, str) or not COLOR_PATTERN.fullmatch(color):
            color = "#202124"
        try:
            size = max(1.0, min(50.0, float(raw.get("size", 3))))
        except (TypeError, ValueError):
            size = 3.0
        points = normalized_points(raw.get("points", []))
        if kind == "image":
            src = raw.get("src")
            if not isinstance(src, str) or not re.match(r"^data:image/(png|jpeg|webp);base64,", src):
                continue
            try:
                x, y = float(raw.get("x", 0)), float(raw.get("y", 0))
                w, h = float(raw.get("w", 0.9)), float(raw.get("h", 0.9))
            except (TypeError, ValueError):
                continue
            if 0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1:
                clean.append(with_object_meta({"type": "image", "src": src, "x": x, "y": y, "w": w, "h": h, "color": color, "size": size}, raw))
            continue
        if kind == "text":
            text_value = raw.get("text")
            if not isinstance(text_value, str) or not text_value.strip():
                continue
            try:
                x, y = float(raw.get("x", 0)), float(raw.get("y", 0))
            except (TypeError, ValueError):
                continue
            if 0 <= x <= 1 and 0 <= y <= 1:
                clean.append(with_object_meta({"type": "text", "text": text_value[:5000], "x": x, "y": y, "color": color, "size": size, "subject": str(raw.get("subject", ""))[:24]}, raw))
            continue
        if kind == "shape":
            shape = raw.get("shape")
            if shape in {"line", "arrow", "rect", "circle", "triangle"} and len(points) >= 2:
                clean.append(with_object_meta({"type": "shape", "shape": shape, "tool": "shape", "color": color, "size": size, "points": points[:2]}, raw))
            continue
        if kind in {"grid", "lines", "ruler", "protractor"}:
            if (kind in {"grid", "lines", "ruler"} and len(points) < 2) or (kind == "protractor" and not points):
                continue
            item: dict[str, Any] = {"type": kind, "color": color, "size": size, "points": points[:1] if kind == "protractor" else points[:2]}
            if kind in {"grid", "lines"}:
                try:
                    item["spacing"] = max(8, min(200, float(raw.get("spacing", 30))))
                except (TypeError, ValueError):
                    item["spacing"] = 30
            if kind == "grid":
                item["axes"] = bool(raw.get("axes", False))
            clean.append(with_object_meta(item, raw))
            continue
        tool = raw.get("tool", "pen")
        if tool in {"pen", "eraser"} and points:
            clean.append(with_object_meta({"tool": tool, "color": color, "size": size, "points": points}, raw))
    return clean


class RoomSocketHub:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = {}

    async def connect(self, code: str, websocket: WebSocket) -> int:
        await websocket.accept()
        peers = self.connections.setdefault(code, set())
        peers.add(websocket)
        return len(peers)

    def disconnect(self, code: str, websocket: WebSocket) -> int:
        peers = self.connections.get(code, set())
        peers.discard(websocket)
        if not peers:
            self.connections.pop(code, None)
            return 0
        return len(peers)

    def count(self, code: str) -> int:
        return len(self.connections.get(code, set()))

    async def broadcast(self, code: str, payload: dict[str, Any], exclude: WebSocket | None = None) -> None:
        peers = list(self.connections.get(code, set()))
        dead: list[WebSocket] = []
        for peer in peers:
            if peer is exclude:
                continue
            try:
                await peer.send_json(payload)
            except Exception:
                dead.append(peer)
        for peer in dead:
            self.disconnect(code, peer)


hub = RoomSocketHub()
socket_tickets: dict[str, tuple[int, str, float]] = {}


@app.get("/readyz")
def readyz():
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"ok": True, "database": "connected", "realtime": "enabled", "api_version": app.version}


@app.post("/api/rooms", status_code=201)
def create_room(payload: RoomCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    title = payload.title.strip()
    if len(title) < 2:
        raise HTTPException(422, "عنوان کلاس باید حداقل دو نویسه باشد.")
    for _ in range(8):
        code = secrets.token_hex(3)[:6].upper()
        if not db.scalar(select(LiveRoom.id).where(LiveRoom.code == code)):
            break
    else:
        raise HTTPException(503, "ساخت کد یکتای کلاس ناموفق بود؛ دوباره تلاش کن.")
    room = LiveRoom(code=code, title=title, host_id=user.id)
    db.add(room)
    db.flush()
    db.add(RoomMember(room_id=room.id, user_id=user.id, display_name=user.name))
    db.add(RoomBoard(id=secrets.token_urlsafe(12), room_id=room.id, title="تخته ۱", strokes=[]))
    db.commit()
    db.refresh(room)
    return room_json(room, db, include_details=True)


@app.get("/api/rooms")
def list_rooms(user: User = Depends(current_user), db: Session = Depends(get_db)):
    ids = select(RoomMember.room_id).where(RoomMember.user_id == user.id)
    rooms = db.scalars(select(LiveRoom).where(LiveRoom.id.in_(ids), LiveRoom.status == "live").order_by(LiveRoom.created_at.desc())).all()
    return [room_json(room, db) for room in rooms]


@app.post("/api/rooms/{code}/join")
def join_room(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not CODE_PATTERN.fullmatch(code.upper()):
        raise HTTPException(404, "کد کلاس معتبر نیست.")
    room = db.scalar(select(LiveRoom).where(LiveRoom.code == code.upper()))
    if not room:
        raise HTTPException(404, "کلاس با این کد پیدا نشد.")
    if room.status != "live":
        raise HTTPException(410, "این کلاس پایان یافته است.")
    member = db.scalar(select(RoomMember).where(RoomMember.room_id == room.id, RoomMember.user_id == user.id))
    if not member:
        member = RoomMember(room_id=room.id, user_id=user.id, display_name=user.name)
        db.add(member)
    else:
        member.display_name = user.name
        member.last_seen_at = utcnow()
    db.commit()
    db.refresh(room)
    return room_json(room, db, include_details=True)


@app.get("/api/rooms/{code}")
def get_room(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    return room_json(room, db, include_details=True)


@app.post("/api/rooms/{code}/boards", status_code=201)
async def create_board(code: str, payload: BoardCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    board = RoomBoard(id=secrets.token_urlsafe(12), room_id=room.id, title=payload.title.strip(), strokes=[])
    db.add(board)
    db.commit()
    db.refresh(board)
    result = board_json(board, include_strokes=False)
    await hub.broadcast(room.code, {"type": "board_created", "board": result})
    return result


@app.post("/api/rooms/{code}/boards/batch", status_code=201)
async def create_boards_batch(code: str, payload: BoardBatchCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    boards = [RoomBoard(id=secrets.token_urlsafe(12), room_id=room.id, title=f"{payload.title_prefix} {index + 1}", strokes=[]) for index in range(payload.count)]
    db.add_all(boards)
    db.commit()
    result = [board_json(board, include_strokes=False) for board in boards]
    await hub.broadcast(room.code, {"type": "board_list", "boards": result})
    return result


@app.get("/api/rooms/{code}/boards")
def list_room_boards(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    boards = db.scalars(select(RoomBoard).where(RoomBoard.room_id == room.id).order_by(RoomBoard.created_at, RoomBoard.id)).all()
    return [board_json(board, include_strokes=False) for board in boards]


@app.get("/api/rooms/{code}/boards/{board_id}")
def get_room_board(code: str, board_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    board = db.scalar(select(RoomBoard).where(RoomBoard.id == board_id, RoomBoard.room_id == room.id))
    if not board:
        raise HTTPException(404, "تخته پیدا نشد.")
    return board_json(board, include_strokes=True)


@app.patch("/api/rooms/{code}/boards/{board_id}")
async def update_board(code: str, board_id: str, payload: BoardUpdate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    board = db.scalar(select(RoomBoard).where(RoomBoard.id == board_id, RoomBoard.room_id == room.id))
    if not board:
        raise HTTPException(404, "تخته پیدا نشد.")
    if payload.title is not None:
        board.title = payload.title.strip()
    if payload.strokes is not None:
        board.strokes = clean_strokes(payload.strokes)
    board.updated_at = utcnow()
    db.commit()
    db.refresh(board)
    result = board_json(board, include_strokes=False)
    await hub.broadcast(room.code, {"type": "board_update", "board": result})
    return result


@app.delete("/api/rooms/{code}/boards/{board_id}")
async def delete_board(code: str, board_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    board = db.scalar(select(RoomBoard).where(RoomBoard.id == board_id, RoomBoard.room_id == room.id))
    if not board:
        raise HTTPException(404, "تخته پیدا نشد.")
    db.delete(board)
    db.commit()
    await hub.broadcast(room.code, {"type": "board_deleted", "board_id": board_id})
    return {"deleted": True}


@app.post("/api/rooms/{code}/messages", status_code=201)
async def create_room_message(code: str, payload: dict[str, Any], user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    body = str(payload.get("text", "")).strip()
    if not body or len(body) > 1000:
        raise HTTPException(422, "پیام باید بین ۱ تا ۱۰۰۰ نویسه باشد.")
    message = RoomMessage(room_id=room.id, user_id=user.id, author=user.name, body=body)
    db.add(message)
    db.commit()
    db.refresh(message)
    result = message_json(message)
    await hub.broadcast(room.code, {"type": "chat", "message": result})
    return result


@app.post("/api/rooms/{code}/socket-ticket")
def create_socket_ticket(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    room, _ = require_room_member(db, code, user)
    now = time.monotonic()
    for key, value in list(socket_tickets.items()):
        if value[2] < now:
            socket_tickets.pop(key, None)
    ticket = secrets.token_urlsafe(32)
    socket_tickets[ticket] = (user.id, room.code, now + 30)
    return {"ticket": ticket, "expires_in": 30}


@app.websocket("/ws/rooms/{code}")
async def room_socket(websocket: WebSocket, code: str):
    origin = websocket.headers.get("origin", "")
    if ALLOWED_ORIGINS != ["*"] and origin and origin not in ALLOWED_ORIGINS:
        await websocket.close(code=4403)
        return
    ticket = websocket.query_params.get("ticket", "")
    ticket_data = socket_tickets.pop(ticket, None)
    if not ticket_data or ticket_data[1] != code.upper() or ticket_data[2] < time.monotonic():
        await websocket.close(code=4401)
        return
    user_id = ticket_data[0]
    db = SessionLocal()
    user = db.get(User, user_id)
    room = db.scalar(select(LiveRoom).where(LiveRoom.code == code.upper()))
    member = db.scalar(select(RoomMember).where(RoomMember.room_id == room.id, RoomMember.user_id == user_id)) if room else None
    if not user or not room or not member or room.status != "live":
        db.close()
        await websocket.close(code=4403)
        return
    member.last_seen_at = utcnow()
    db.commit()
    await hub.connect(room.code, websocket)
    await hub.broadcast(room.code, {"type": "presence", "online": hub.count(room.code), "user": user.name}, exclude=websocket)
    try:
        await websocket.send_json({"type": "ready", "room": room_json(room, db, include_details=True), "online": hub.count(room.code)})
        while True:
            payload = await websocket.receive_json()
            event_type = payload.get("type") if isinstance(payload, dict) else None
            if event_type == "board_update":
                board_id = str(payload.get("board_id", ""))
                board = db.scalar(select(RoomBoard).where(RoomBoard.id == board_id, RoomBoard.room_id == room.id))
                if not board:
                    await websocket.send_json({"type": "error", "message": "تخته پیدا نشد."})
                    continue
                raw_strokes = payload.get("strokes", [])
                if not isinstance(raw_strokes, list):
                    await websocket.send_json({"type": "error", "message": "ساختار تخته معتبر نیست."})
                    continue
                try:
                    strokes = clean_strokes(raw_strokes)
                except HTTPException as exc:
                    await websocket.send_json({"type": "error", "message": str(exc.detail)})
                    continue
                board.strokes = strokes
                board.updated_at = utcnow()
                db.commit()
                await hub.broadcast(room.code, {"type": "board_update", "board": board_json(board, include_strokes=False), "by": user.name}, exclude=websocket)
            elif event_type == "board_stroke":
                board_id = str(payload.get("board_id", ""))
                board = db.scalar(select(RoomBoard).where(RoomBoard.id == board_id, RoomBoard.room_id == room.id))
                if not board:
                    await websocket.send_json({"type": "error", "message": "تخته پیدا نشد."})
                    continue
                try:
                    stroke = clean_strokes([payload.get("stroke")])
                except HTTPException as exc:
                    await websocket.send_json({"type": "error", "message": str(exc.detail)})
                    continue
                if not stroke:
                    await websocket.send_json({"type": "error", "message": "خط یا شکل معتبر نیست."})
                    continue
                board.strokes = clean_strokes([*(board.strokes or []), *stroke])
                board.updated_at = utcnow()
                db.commit()
                await hub.broadcast(room.code, {"type": "board_stroke", "board_id": board.id, "stroke": stroke[0], "updated_at": board.updated_at.isoformat(), "by": user.name}, exclude=websocket)
                await websocket.send_json({"type": "board_stroke_ack", "board_id": board.id, "updated_at": board.updated_at.isoformat()})
            elif event_type == "board_page":
                board_id = str(payload.get("board_id", ""))
                board = db.scalar(select(RoomBoard).where(RoomBoard.id == board_id, RoomBoard.room_id == room.id))
                if not board:
                    await websocket.send_json({"type": "error", "message": "تخته پیدا نشد."})
                    continue
                mode = payload.get("transition") if payload.get("transition") in {"smooth", "step"} else "step"
                await hub.broadcast(room.code, {"type": "board_page", "board_id": board.id, "title": board.title, "transition": mode, "by": user.name}, exclude=websocket)
            elif event_type == "chat":
                body = str(payload.get("text", "")).strip()
                if not body or len(body) > 1000:
                    await websocket.send_json({"type": "error", "message": "پیام باید بین ۱ تا ۱۰۰۰ نویسه باشد."})
                    continue
                message = RoomMessage(room_id=room.id, user_id=user.id, author=user.name, body=body)
                db.add(message)
                db.commit()
                db.refresh(message)
                await hub.broadcast(room.code, {"type": "chat", "message": message_json(message)})
            elif event_type == "refresh":
                await hub.broadcast(room.code, {"type": "refresh"})
            elif event_type == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        online = hub.disconnect(room.code, websocket)
        db.close()
        await hub.broadcast(room.code, {"type": "presence", "online": online, "user": user.name})


@app.post("/api/rooms/{code}/media-token")
def create_media_token(code: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Issue a short-lived LiveKit token only to an authenticated room member."""
    room, _member = require_room_member(db, code, user)
    livekit_url = os.getenv("LIVEKIT_URL", "").strip()
    api_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    api_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if not (livekit_url and api_key and api_secret):
        raise HTTPException(503, "سرویس صوتی و تصویری هنوز روی سرور پیکربندی نشده است.")

    token = (
        livekit_api.AccessToken(api_key, api_secret)
        .with_identity(str(user.id))
        .with_name(user.name)
        .with_ttl(timedelta(hours=4))
        .with_grants(livekit_api.VideoGrants(
            room_join=True,
            room=room.code,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True,
        ))
        .to_jwt()
    )

    ice_servers = []
    turn_secret = os.getenv("TURN_SECRET", "").strip()
    turn_domain = os.getenv("TURN_DOMAIN", "").strip()
    if turn_secret and turn_domain:
        expiry = int(time.time()) + 14400
        username = f"{expiry}:{user.id}"
        credential = base64.b64encode(
            hmac.new(turn_secret.encode(), username.encode(), hashlib.sha1).digest()
        ).decode()
        ice_servers.append({
            "urls": [
                f"turn:{turn_domain}:3478?transport=udp",
                f"turn:{turn_domain}:3478?transport=tcp",
                f"turns:{turn_domain}:5349?transport=tcp",
            ],
            "username": username,
            "credential": credential,
        })

    return {
        "token": token,
        "url": livekit_url,
        "room": room.code,
        "identity": str(user.id),
        "name": user.name,
        "ice_servers": ice_servers,
        "expires_in": 14400,
    }
