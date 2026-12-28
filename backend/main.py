from __future__ import annotations

import os
import uuid
import base64
import binascii
import json
import math
import httpx
from datetime import datetime, timedelta, timezone
from collections import defaultdict, deque
import time
from pathlib import Path
from typing import Optional

import boto3
import jwt
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status, Request, Query
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, create_engine, func, inspect, select, text as sql_text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker, selectinload
from pydantic import BaseModel, Field

APP_DIR = Path(__file__).resolve().parent
if os.getenv("ENVIRONMENT") == "production" and not os.getenv("DATABASE_URL"):
    raise RuntimeError("DATABASE_URL must point to a persistent PostgreSQL database in production")
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{APP_DIR / 'hamkelas.db'}")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://") and "+psycopg" not in DATABASE_URL:
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

SECRET_KEY = os.getenv("SECRET_KEY", "")
if not SECRET_KEY and os.getenv("ENVIRONMENT") == "production":
    raise RuntimeError("SECRET_KEY must be configured in production")
SECRET_KEY = SECRET_KEY or "dev-only-change-this-secret-before-deploy"
TOKEN_MINUTES = int(os.getenv("TOKEN_MINUTES", "10080"))
ADMIN_EMAILS = {item.strip().lower() for item in os.getenv("ADMIN_EMAILS", "").split(",") if item.strip()}
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(APP_DIR / "uploads")))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(500 * 1024 * 1024)))
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
ALLOWED_ORIGINS = [x.strip() for x in os.getenv("ALLOWED_ORIGINS", "*").split(",") if x.strip()]

S3_BUCKET = os.getenv("S3_BUCKET", "")
S3_PUBLIC_BASE_URL = os.getenv("S3_PUBLIC_BASE_URL", "").rstrip("/")
ALLOW_LOCAL_MEDIA_STORAGE = os.getenv("ALLOW_LOCAL_MEDIA_STORAGE", "false").strip().lower() in {"1", "true", "yes"}
s3 = None
if S3_BUCKET:
    s3 = boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT_URL") or None,
        aws_access_key_id=os.getenv("S3_ACCESS_KEY") or None,
        aws_secret_access_key=os.getenv("S3_SECRET_KEY") or None,
        region_name=os.getenv("S3_REGION") or None,
    )

password_hash = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    account_type: Mapped[str] = mapped_column(String(30), default="personal")
    profile_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    posts: Mapped[list["Post"]] = relationship(back_populates="owner")


class Post(Base):
    __tablename__ = "posts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12), index=True)
    title: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(60), default="سایر")
    visibility: Mapped[str] = mapped_column(String(12), default="public", index=True)
    media_key: Mapped[str] = mapped_column(String(500))
    media_url: Mapped[str] = mapped_column(String(1000))
    mime_type: Mapped[str] = mapped_column(String(120))
    file_name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    owner: Mapped[User] = relationship(back_populates="posts")
    likes: Mapped[list["Like"]] = relationship(back_populates="post", cascade="all, delete-orphan")
    thumbnail_asset: Mapped[Optional["PostThumbnail"]] = relationship(back_populates="post", uselist=False, cascade="all, delete-orphan")


class PostThumbnail(Base):
    __tablename__ = "post_thumbnails"
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True)
    media_key: Mapped[str] = mapped_column(String(500), unique=True, index=True)
    mime_type: Mapped[str] = mapped_column(String(120))
    post: Mapped["Post"] = relationship(back_populates="thumbnail_asset")


class Like(Base):
    __tablename__ = "likes"
    __table_args__ = (UniqueConstraint("post_id", "user_id", name="uq_like_post_user"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    post: Mapped[Post] = relationship(back_populates="likes")


class Comment(Base):
    __tablename__ = "comments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    author_name: Mapped[str] = mapped_column(String(60))
    body: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class Follow(Base):
    __tablename__ = "follows"
    __table_args__ = (UniqueConstraint("follower_id", "followed_id", name="uq_follow_pair"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    follower_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    followed_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class ContentReport(Base):
    __tablename__ = "content_reports"
    __table_args__ = (UniqueConstraint("post_id", "reporter_id", name="uq_report_post_reporter"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(30))
    details: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    reviewed_by: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ReportCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=30)
    details: str = Field(default="", max_length=500)


class ReportReview(BaseModel):
    status: str = Field(min_length=1, max_length=20)
    hide_post: bool = False


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=500)


def comment_json(comment: Comment) -> dict:
    return {
        "id": comment.id,
        "post_id": comment.post_id,
        "author": comment.author_name,
        "body": comment.body,
        "created_at": comment.created_at.isoformat(),
    }


Base.metadata.create_all(bind=engine)
with engine.begin() as connection:
    user_columns = {column["name"] for column in inspect(connection).get_columns("users")}
    if "profile_json" not in user_columns:
        connection.execute(sql_text("ALTER TABLE users ADD COLUMN profile_json TEXT"))

app = FastAPI(title="SIRTA API", version="0.4.0", description="Python API for the SIRTA learning and video platform")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS if ALLOWED_ORIGINS != ["*"] else ["*"],
    allow_credentials=ALLOWED_ORIGINS != ["*"],
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

class InMemoryRateLimitMiddleware(BaseHTTPMiddleware):
    """Per-process safety net. Use a shared Redis limiter before scaling to multiple workers."""
    def __init__(self, app):
        super().__init__(app)
        self.windows = defaultdict(deque)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or path in {"/healthz", "/readyz"}:
            return await call_next(request)
        if path in {"/api/auth/login", "/api/auth/register"}:
            bucket, maximum = "auth", 30
        elif path.startswith("/api/ai/"):
            bucket, maximum = "ai", 8
        elif path.startswith("/api/"):
            bucket, maximum = path.split("/", 3)[2] if len(path.split("/", 3)) > 2 else "api", 120
        else:
            return await call_next(request)
        client = request.client.host if request.client else "unknown"
        key = (client, bucket)
        now = time.monotonic()
        queue = self.windows[key]
        while queue and now - queue[0] >= 60:
            queue.popleft()
        if len(queue) >= maximum:
            return JSONResponse(
                {"detail": "تعداد درخواست‌ها بیش از حد مجاز است؛ یک دقیقه دیگر دوباره تلاش کن."},
                status_code=429,
                headers={"Retry-After": "60"},
            )
        queue.append(now)
        return await call_next(request)


app.add_middleware(InMemoryRateLimitMiddleware)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def issue_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user.id), "iat": now, "exp": now + timedelta(minutes=TOKEN_MINUTES)}, SECRET_KEY, algorithm="HS256")


def current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=401, detail="برای این کار وارد حساب شو.")
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"])
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(status_code=401, detail="نشست معتبر نیست؛ دوباره وارد شو.")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="حساب کاربری پیدا نشد.")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.account_type != "admin":
        raise HTTPException(403, "دسترسی مدیر سامانه لازم است.")
    return user


def user_json(user: User) -> dict:
    try:
        role_details = json.loads(user.profile_json or "{}")
    except (TypeError, ValueError):
        role_details = {}
    return {"id": user.id, "name": user.name, "email": user.email, "type": user.account_type, "role_details": role_details if isinstance(role_details, dict) else {}}


def private_media_url(key: str, owner_id: int, visibility: str, viewer_id: Optional[int]) -> str:
    url = f"/api/media/{key}"
    if visibility != "public" and viewer_id == owner_id:
        access = jwt.encode(
            {
                "sub": str(owner_id),
                "media": key,
                "purpose": "private-media",
                "exp": datetime.now(timezone.utc) + timedelta(hours=1),
            },
            SECRET_KEY,
            algorithm="HS256",
        )
        url += "?access=" + access
    return url


def post_json(post: Post, viewer_id: Optional[int] = None) -> dict:
    media_url = private_media_url(post.media_key, post.owner_id, post.visibility, viewer_id)
    thumbnail_url = (
        private_media_url(post.thumbnail_asset.media_key, post.owner_id, post.visibility, viewer_id)
        if post.thumbnail_asset else None
    )
    return {
        "id": post.id,
        "kind": post.kind,
        "title": post.title,
        "description": post.description,
        "category": post.category,
        "visibility": post.visibility,
        "author": post.owner.name,
        "owner_id": post.owner_id,
        "likes": len(post.likes),
        "liked": viewer_id is not None and any(x.user_id == viewer_id for x in post.likes),
        "media_url": media_url,
        "thumbnail_url": thumbnail_url,
        "mime_type": post.mime_type,
        "file_name": post.file_name,
        "created_at": post.created_at.isoformat(),
    }


def detect_media_type(path: Path, kind: str) -> str:
    with path.open("rb") as source:
        header = source.read(32)
    if kind == "photo":
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if header.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if header.startswith((b"GIF87a", b"GIF89a")):
            return "image/gif"
        if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
            return "image/webp"
    else:
        if len(header) >= 12 and header[4:8] == b"ftyp":
            return "video/quicktime" if header[8:12] in {b"qt  "} else "video/mp4"
        if header.startswith(b"\x1a\x45\xdf\xa3"):
            return "video/webm"
        if header.startswith(b"RIFF") and header[8:12] == b"AVI ":
            return "video/x-msvideo"
        if header.startswith(b"OggS"):
            return "video/ogg"
        if header.startswith((b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3")):
            return "video/mpeg"
    raise HTTPException(415, "ساختار واقعی فایل با نوع رسانه پشتیبانی‌شده مطابقت ندارد.")


def save_media(upload: UploadFile, key: str, temp_path: Path, content_type: Optional[str] = None) -> str:
    if not s3 and os.getenv("ENVIRONMENT") == "production" and not ALLOW_LOCAL_MEDIA_STORAGE:
        temp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=503, detail="ذخیره‌سازی رسانه هنوز پیکربندی نشده است؛ برای آپلود، فضای S3-compatible را متصل کن.")
    if s3:
        try:
            s3.upload_file(str(temp_path), S3_BUCKET, key, ExtraArgs={"ContentType": content_type or upload.content_type or "application/octet-stream"})
        except (BotoCoreError, ClientError) as exc:
            raise HTTPException(status_code=502, detail="ذخیره فایل در فضای ابری ناموفق بود.") from exc
        finally:
            temp_path.unlink(missing_ok=True)
        return f"/api/media/{key}"
    destination = UPLOAD_DIR / key
    destination.parent.mkdir(parents=True, exist_ok=True)
    os.replace(temp_path, destination)
    return f"/api/media/{key}"

@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "hamkelas-api", "version": app.version}


class WhiteboardAIRequest(BaseModel):
    action: str = Field(min_length=1, max_length=30)
    question: str = Field(default="", max_length=4000)
    image_data_url: Optional[str] = Field(default=None, max_length=6_000_000)


_WHITEBOARD_AI_TASKS = {
    "transcribe": "متن و فرمول‌های روی تخته را با حفظ زبان فارسی و نمادگذاری ریاضی بازنویسی کن. بخش‌های ناخوانا را حدس نزن و با [ناخوانا] مشخص کن.",
    "explain": "محتوای تخته را برای دانش‌آموز دبیرستانی ساده، مرحله‌به‌مرحله و با توضیح چرایی هر مرحله آموزش بده.",
    "solve": "مسئله را دقیق و مرحله‌به‌مرحله حل کن. داده‌ها، خواسته، فرمول‌ها، جایگذاری و پاسخ نهایی را جدا کن. اگر صورت مسئله ناقص است، صریح بگو.",
    "notes": "از محتوای تخته یک جزوه مرتب فارسی با عنوان، تیترهای کوتاه، تعریف‌ها، فرمول‌ها و نکات مهم بساز. چیزی را که در تصویر نیست به‌عنوان واقعیت درس اضافه نکن.",
    "quiz": "پنج سؤال آموزشی متناسب با محتوای تخته بساز؛ ترکیبی از مفهومی و محاسباتی. در پایان پاسخ‌نامه کوتاه و تشریحی بده.",
    "graph": "تابع یا رابطه ریاضی را از درخواست کاربر استخراج کن و نقاط نمونه برای رسم نمودار تولید کن. اگر تابع مشخص نیست سؤال روشن‌کننده بخواه."
}


@app.post("/api/ai/whiteboard-assist")
async def whiteboard_ai_assist(
    payload: WhiteboardAIRequest,
    user: User = Depends(current_user),
):
    """Run an explicitly requested AI action on a whiteboard snapshot or text prompt."""
    if not OPENAI_API_KEY:
        raise HTTPException(503, "سرویس هوش مصنوعی هنوز روی سرور پیکربندی نشده است.")
    action = payload.action.strip().lower()
    if action not in _WHITEBOARD_AI_TASKS:
        raise HTTPException(422, "نوع درخواست هوشمند معتبر نیست.")
    question = payload.question.strip()
    if action == "graph" and not question:
        raise HTTPException(422, "برای رسم نمودار، تابع یا رابطه را وارد کن.")
    if not question and not payload.image_data_url:
        raise HTTPException(422, "متن درخواست یا تصویر تخته را ارسال کن.")

    image_url = None
    if payload.image_data_url:
        prefix, separator, encoded = payload.image_data_url.partition(",")
        if not separator or prefix not in {
            "data:image/png;base64",
            "data:image/jpeg;base64",
            "data:image/webp;base64",
        }:
            raise HTTPException(422, "فرمت تصویر تخته معتبر نیست.")
        try:
            image_bytes = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(422, "داده تصویر معتبر نیست.")
        if not image_bytes or len(image_bytes) > 4 * 1024 * 1024:
            raise HTTPException(413, "حجم تصویر ارسالی باید حداکثر ۴ مگابایت باشد.")
        image_url = payload.image_data_url

    system_prompt = (
        "تو دستیار آموزشی فارسی سیرتا هستی. پاسخ دقیق، روشن و متناسب با سطح دبیرستان بده. "
        "زبان پاسخ فارسی باشد؛ فرمول‌ها را خوانا بنویس. اگر تصویر مبهم یا اطلاعات ناکافی است، "
        "ابهام را اعلام کن و چیزی را جعل نکن. "
        + _WHITEBOARD_AI_TASKS[action]
    )
    if action == "graph":
        system_prompt += (
            " فقط یک شیء JSON معتبر برگردان و هیچ متن دیگری ننویس. ساختار دقیق: "
            '{"equation":"...","explanation":"...","x_min":-10,"x_max":10,'
            '"y_min":-10,"y_max":10,"points":[{"x":0,"y":0}]}. '
            "بین ۲ تا ۱۰۱ نقطه مرتب‌شده از چپ به راست تولید کن؛ نقاط باید عددی و متناهی باشند. "
            "دامنه و برد را طوری انتخاب کن که شکل اصلی تابع دیده شود."
        )

    user_content = [{"type": "text", "text": question or "لطفاً محتوای تصویر تخته را بررسی کن."}]
    if image_url:
        user_content.append({"type": "image_url", "image_url": {"url": image_url, "detail": "high"}})
    request_body = {
        "model": OPENAI_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.2,
        "max_tokens": 2200,
    }
    if action == "graph":
        request_body["response_format"] = {"type": "json_object"}

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(75.0, connect=10.0)) as client:
            response = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json"},
                json=request_body,
            )
            response.raise_for_status()
            completion = response.json()
    except httpx.TimeoutException:
        raise HTTPException(504, "پاسخ هوش مصنوعی بیش از حد طول کشید؛ دوباره تلاش کن.")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429:
            raise HTTPException(503, "سرویس هوش مصنوعی فعلاً شلوغ است؛ کمی بعد دوباره تلاش کن.")
        raise HTTPException(502, "ارتباط با سرویس هوش مصنوعی ناموفق بود.")
    except httpx.RequestError:
        raise HTTPException(502, "اتصال به سرویس هوش مصنوعی برقرار نشد.")

    try:
        answer_text = completion["choices"][0]["message"]["content"]
        if not isinstance(answer_text, str) or not answer_text.strip():
            raise ValueError("empty response")
    except (KeyError, IndexError, TypeError, ValueError):
        raise HTTPException(502, "پاسخ هوش مصنوعی قابل پردازش نبود.")

    if action != "graph":
        return {"action": action, "answer": answer_text.strip(), "graph": None}

    try:
        graph = json.loads(answer_text)
        x_min, x_max = float(graph["x_min"]), float(graph["x_max"])
        y_min, y_max = float(graph["y_min"]), float(graph["y_max"])
        raw_points = graph["points"]
        if (
            not all(math.isfinite(value) for value in (x_min, x_max, y_min, y_max))
            or x_min >= x_max or y_min >= y_max
            or max(abs(x_min), abs(x_max), abs(y_min), abs(y_max)) > 100000
            or not isinstance(raw_points, list) or not 2 <= len(raw_points) <= 101
        ):
            raise ValueError("invalid graph bounds")
        points = []
        for point in raw_points:
            x, y = float(point["x"]), float(point["y"])
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError("non-finite graph point")
            if x_min <= x <= x_max and y_min <= y <= y_max:
                points.append({"x": x, "y": y})
        if len(points) < 2:
            raise ValueError("not enough visible points")
        return {
            "action": action,
            "answer": str(graph.get("explanation", "نمودار آماده شد."))[:4000],
            "graph": {
                "equation": str(graph.get("equation", ""))[:200],
                "x_min": x_min, "x_max": x_max, "y_min": y_min, "y_max": y_max,
                "points": points,
            },
        }
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise HTTPException(502, "داده نمودار از هوش مصنوعی معتبر نبود؛ درخواست را دوباره اجرا کن.")



@app.post("/api/auth/register", status_code=201)
def register(
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    account_type: str = Form("personal"),
    profile_details: str = Form("{}"),
    db: Session = Depends(get_db),
):
    clean_email = email.strip().lower()
    clean_name = name.strip()
    if len(clean_name) < 2 or len(clean_name) > 60:
        raise HTTPException(422, "نام نمایشی باید بین ۲ تا ۶۰ نویسه باشد.")
    if "@" not in clean_email or len(clean_email) > 254:
        raise HTTPException(422, "ایمیل معتبر وارد کن.")
    if len(password) < 8:
        raise HTTPException(422, "رمز عبور باید حداقل ۸ نویسه باشد.")
    if db.scalar(select(User).where(User.email == clean_email)):
        raise HTTPException(409, "این ایمیل قبلاً ثبت شده است.")
    try:
        parsed_profile = json.loads(profile_details or "{}")
    except (TypeError, ValueError):
        raise HTTPException(422, "اطلاعات تکمیلی حساب معتبر نیست.")
    if not isinstance(parsed_profile, dict) or len(profile_details) > 8000:
        raise HTTPException(422, "حجم اطلاعات تکمیلی حساب بیش از حد مجاز است.")
    clean_profile = {str(key)[:60]: str(value)[:300] for key, value in parsed_profile.items() if isinstance(value, (str, int, float, bool))}
    allowed_types = {"personal", "student", "teacher", "school", "business"}
    user = User(name=clean_name, email=clean_email, password_hash=password_hash.hash(password), account_type="admin" if clean_email in ADMIN_EMAILS else (account_type if account_type in allowed_types else "personal"), profile_json=json.dumps(clean_profile, ensure_ascii=False))
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"access_token": issue_token(user), "token_type": "bearer", "user": user_json(user)}


@app.post("/api/auth/login")
def login(email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if not user or not password_hash.verify(password, user.password_hash):
        raise HTTPException(401, "ایمیل یا رمز عبور اشتباه است.")
    return {"access_token": issue_token(user), "token_type": "bearer", "user": user_json(user)}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)):
    return user_json(user)


@app.get("/api/posts")
def list_posts(
    limit: int = 30,
    offset: int = 0,
    db: Session = Depends(get_db),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
):
    viewer_id = None
    if credentials:
        try:
            payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"])
            viewer_id = int(payload["sub"])
        except (jwt.InvalidTokenError, KeyError, ValueError):
            viewer_id = None
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    posts = db.scalars(
        select(Post)
        .where(Post.visibility == "public")
        .options(selectinload(Post.owner), selectinload(Post.likes), selectinload(Post.thumbnail_asset))
        .order_by(Post.created_at.desc(), Post.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [post_json(post, viewer_id) for post in posts]


@app.get("/api/posts/mine")
def list_my_posts(
    limit: int = 100,
    offset: int = 0,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Return only the authenticated user's own public and private posts."""
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    posts = db.scalars(
        select(Post)
        .where(Post.owner_id == user.id)
        .options(selectinload(Post.owner), selectinload(Post.likes))
        .order_by(Post.created_at.desc(), Post.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [post_json(post, user.id) for post in posts]


@app.post("/api/posts", status_code=201)
async def create_post(
    file: UploadFile = File(...),
    title: str = Form(...),
    description: str = Form(""),
    category: str = Form("سایر"),
    kind: str = Form(...),
    visibility: str = Form("public"),
    thumbnail: Optional[UploadFile] = File(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    if kind not in {"short", "photo", "long"}:
        raise HTTPException(422, "نوع محتوا معتبر نیست.")
    mime = file.content_type or "application/octet-stream"
    if kind == "photo" and not mime.startswith("image/"):
        raise HTTPException(415, "برای انتشار عکس باید فایل تصویری انتخاب کنی.")
    if kind != "photo" and not mime.startswith("video/"):
        raise HTTPException(415, "برای انتشار ویدئو باید فایل ویدئویی انتخاب کنی.")
    if not title.strip() or len(title.strip()) > 100:
        raise HTTPException(422, "عنوان محتوا الزامی و حداکثر ۱۰۰ نویسه است.")

    temp_path = UPLOAD_DIR / (".upload-" + uuid.uuid4().hex)
    size = 0
    try:
        with temp_path.open("wb") as target:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "حجم فایل از حد مجاز بیشتر است.")
                target.write(chunk)
        if size == 0:
            raise HTTPException(400, "فایل خالی است.")
        mime = detect_media_type(temp_path, kind)
        key = f"{uuid.uuid4().hex}{Path(file.filename or '').suffix[:12]}"
        media_url = save_media(file, key, temp_path, mime)
    finally:
        temp_path.unlink(missing_ok=True)

    thumb_key = None
    thumb_mime = None
    if thumbnail and thumbnail.filename:
        thumb_path = UPLOAD_DIR / (".upload-thumb-" + uuid.uuid4().hex)
        thumb_size = 0
        try:
            with thumb_path.open("wb") as target:
                while chunk := await thumbnail.read(256 * 1024):
                    thumb_size += len(chunk)
                    if thumb_size > 10 * 1024 * 1024:
                        raise HTTPException(413, "حجم تصویر بندانگشتی نباید بیشتر از ۱۰ مگابایت باشد.")
                    target.write(chunk)
            with thumb_path.open("rb") as source:
                header = source.read(16)
            if header.startswith(b"\x89PNG\r\n\x1a\n"):
                thumb_mime = "image/png"
            elif header.startswith(b"\xff\xd8\xff"):
                thumb_mime = "image/jpeg"
            elif header.startswith((b"GIF87a", b"GIF89a")):
                thumb_mime = "image/gif"
            elif header.startswith(b"RIFF") and header[8:12] == b"WEBP":
                thumb_mime = "image/webp"
            else:
                raise HTTPException(415, "فرمت تصویر بندانگشتی معتبر نیست؛ JPG، PNG، GIF یا WebP انتخاب کن.")
            if thumb_size == 0:
                raise HTTPException(400, "تصویر بندانگشتی خالی است.")
            thumb_key = f"{uuid.uuid4().hex}{Path(thumbnail.filename or '').suffix[:12]}"
            save_media(thumbnail, thumb_key, thumb_path, thumb_mime)
        finally:
            thumb_path.unlink(missing_ok=True)

    post = Post(owner_id=user.id, kind=kind, title=title.strip(), description=description[:2000], category=category[:60], visibility="private" if visibility == "private" else "public", media_key=key, media_url=media_url, mime_type=mime, file_name=(file.filename or "upload")[:255])
    db.add(post)
    db.flush()
    if thumb_key:
        db.add(PostThumbnail(post_id=post.id, media_key=thumb_key, mime_type=thumb_mime or "image/jpeg"))
    db.commit()
    db.refresh(post)
    return post_json(post, user.id)


@app.patch("/api/posts/{post_id}")
def update_post(
    post_id: int,
    title: Optional[str] = Form(None),
    description: Optional[str] = Form(None),
    category: Optional[str] = Form(None),
    visibility: Optional[str] = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    post = db.get(Post, post_id)
    if not post or post.owner_id != user.id:
        raise HTTPException(404, "محتوا پیدا نشد.")
    if title is not None:
        clean_title = title.strip()
        if not clean_title or len(clean_title) > 100:
            raise HTTPException(422, "عنوان باید بین ۱ تا ۱۰۰ نویسه باشد.")
        post.title = clean_title
    if description is not None:
        post.description = description[:2000]
    if category is not None:
        post.category = category.strip()[:60] or "سایر"
    if visibility is not None:
        if visibility not in {"public", "private"}:
            raise HTTPException(422, "وضعیت انتشار معتبر نیست.")
        post.visibility = visibility
    db.commit()
    db.refresh(post)
    return post_json(post, user.id)


@app.post("/api/posts/{post_id}/reports", status_code=201)
def create_content_report(
    post_id: int,
    payload: ReportCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    post = db.get(Post, post_id)
    if not post or post.owner_id == user.id or (post.visibility != "public" and post.owner_id != user.id):
        raise HTTPException(404, "محتوا پیدا نشد.")
    allowed_reasons = {"spam", "inappropriate", "misinformation", "harassment", "other"}
    if payload.reason not in allowed_reasons:
        raise HTTPException(422, "دلیل گزارش معتبر نیست.")
    existing = db.scalar(select(ContentReport).where(ContentReport.post_id == post_id, ContentReport.reporter_id == user.id))
    if existing:
        raise HTTPException(409, "این محتوا را قبلاً گزارش کرده‌ای.")
    report = ContentReport(post_id=post_id, reporter_id=user.id, reason=payload.reason, details=payload.details.strip())
    db.add(report)
    db.commit()
    db.refresh(report)
    return {"id": report.id, "status": report.status, "created_at": report.created_at.isoformat()}


@app.get("/api/admin/reports")
def list_content_reports(
    status_filter: str = "pending",
    limit: int = 50,
    offset: int = 0,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = select(ContentReport).order_by(ContentReport.created_at.asc(), ContentReport.id.asc())
    if status_filter != "all":
        query = query.where(ContentReport.status == status_filter)
    reports = db.scalars(query.offset(max(0, offset)).limit(max(1, min(limit, 100)))).all()
    return [
        {
            "id": report.id,
            "post_id": report.post_id,
            "reporter_id": report.reporter_id,
            "reason": report.reason,
            "details": report.details,
            "status": report.status,
            "created_at": report.created_at.isoformat(),
        }
        for report in reports
    ]


@app.patch("/api/admin/reports/{report_id}")
def review_content_report(
    report_id: int,
    payload: ReportReview,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if payload.status not in {"reviewed", "dismissed"}:
        raise HTTPException(422, "وضعیت رسیدگی معتبر نیست.")
    report = db.get(ContentReport, report_id)
    if not report:
        raise HTTPException(404, "گزارش پیدا نشد.")
    report.status = payload.status
    report.reviewed_by = admin.id
    report.reviewed_at = datetime.now(timezone.utc)
    post = db.get(Post, report.post_id)
    if payload.hide_post and post:
        post.visibility = "private"
    db.commit()
    return {"id": report.id, "status": report.status, "post_hidden": bool(payload.hide_post and post)}


@app.get("/api/posts/{post_id}/comments")
def list_comments(
    post_id: int,
    limit: int = 100,
    offset: int = 0,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    post = db.get(Post, post_id)
    if not post or (post.visibility != "public" and post.owner_id != user.id):
        raise HTTPException(404, "محتوا پیدا نشد.")
    comments = db.scalars(
        select(Comment)
        .where(Comment.post_id == post_id)
        .order_by(Comment.created_at.asc(), Comment.id.asc())
        .offset(max(0, offset))
        .limit(max(1, min(limit, 100)))
    ).all()
    return [comment_json(comment) for comment in comments]


@app.post("/api/posts/{post_id}/comments", status_code=201)
def create_comment(
    post_id: int,
    payload: CommentCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    post = db.get(Post, post_id)
    if not post or (post.visibility != "public" and post.owner_id != user.id):
        raise HTTPException(404, "محتوا پیدا نشد.")
    body = payload.body.strip()
    if not body:
        raise HTTPException(422, "متن نظر نمی‌تواند خالی باشد.")
    comment = Comment(post_id=post_id, user_id=user.id, author_name=user.name, body=body)
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return comment_json(comment)


@app.delete("/api/comments/{comment_id}")
def delete_comment(
    comment_id: int,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    comment = db.get(Comment, comment_id)
    if not comment:
        raise HTTPException(404, "نظر پیدا نشد.")
    post = db.get(Post, comment.post_id)
    if comment.user_id != user.id and (not post or post.owner_id != user.id):
        raise HTTPException(404, "نظر پیدا نشد.")
    db.delete(comment)
    db.commit()
    return {"deleted": True}


@app.get("/api/users/me/following")
def list_my_following(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Follow.followed_id).where(Follow.follower_id == user.id).order_by(Follow.followed_id)).all()


@app.post("/api/users/{target_id}/follow")
def toggle_follow(target_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if target_id == user.id:
        raise HTTPException(422, "نمی‌توانی خودت را دنبال کنی.")
    target = db.get(User, target_id)
    if not target:
        raise HTTPException(404, "کاربر پیدا نشد.")
    follow = db.scalar(select(Follow).where(Follow.follower_id == user.id, Follow.followed_id == target_id))
    if follow:
        db.delete(follow)
        following = False
    else:
        db.add(Follow(follower_id=user.id, followed_id=target_id))
        following = True
    db.commit()
    followers = db.scalar(select(func.count(Follow.id)).where(Follow.followed_id == target_id)) or 0
    return {"following": following, "followers_count": followers}


@app.get("/api/users/{target_id}/stats")
def user_social_stats(target_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not db.get(User, target_id):
        raise HTTPException(404, "کاربر پیدا نشد.")
    followers = db.scalar(select(func.count(Follow.id)).where(Follow.followed_id == target_id)) or 0
    following = db.scalar(select(func.count(Follow.id)).where(Follow.follower_id == target_id)) or 0
    return {"followers": followers, "following": following}


@app.post("/api/posts/{post_id}/like")
def toggle_like(post_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if not post or (post.visibility != "public" and post.owner_id != user.id):
        raise HTTPException(404, "محتوا پیدا نشد.")
    like = db.scalar(select(Like).where(Like.post_id == post_id, Like.user_id == user.id))
    if like:
        db.delete(like)
        liked = False
    else:
        db.add(Like(post_id=post_id, user_id=user.id))
        liked = True
    db.commit()
    count = db.scalar(select(func.count(Like.id)).where(Like.post_id == post_id)) or 0
    return {"liked": liked, "likes": count}


@app.delete("/api/posts/{post_id}")
def delete_post(post_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    post = db.get(Post, post_id)
    if not post or post.owner_id != user.id:
        raise HTTPException(404, "محتوا پیدا نشد.")
    thumbnail = db.get(PostThumbnail, post.id)
    keys = [post.media_key] + ([thumbnail.media_key] if thumbnail else [])
    for key in keys:
        if s3:
            try:
                s3.delete_object(Bucket=S3_BUCKET, Key=key)
            except (BotoCoreError, ClientError):
                pass
        else:
            try:
                (UPLOAD_DIR / key).unlink(missing_ok=True)
            except OSError:
                pass
    db.query(Comment).filter(Comment.post_id == post_id).delete(synchronize_session=False)
    db.query(ContentReport).filter(ContentReport.post_id == post_id).delete(synchronize_session=False)
    db.delete(post)
    db.commit()
    return {"deleted": True}


@app.get("/api/media/{key}")
def get_media(
    key: str,
    access: Optional[str] = Query(None),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
):
    if "/" in key or chr(92) in key or key.startswith("."):
        raise HTTPException(400, "مسیر فایل نامعتبر است.")
    post = db.scalar(select(Post).where(Post.media_key == key))
    thumbnail_asset = None
    if not post:
        thumbnail_asset = db.scalar(select(PostThumbnail).where(PostThumbnail.media_key == key))
        if thumbnail_asset:
            post = db.get(Post, thumbnail_asset.post_id)
    if not post:
        raise HTTPException(404, "فایل پیدا نشد.")
    if post.visibility != "public":
        viewer_id = None
        if credentials:
            try:
                viewer_id = int(jwt.decode(credentials.credentials, SECRET_KEY, algorithms=["HS256"])["sub"])
            except (jwt.InvalidTokenError, KeyError, ValueError):
                viewer_id = None
        if viewer_id != post.owner_id and access:
            try:
                claims = jwt.decode(access, SECRET_KEY, algorithms=["HS256"])
                if claims.get("purpose") == "private-media" and claims.get("media") == key:
                    viewer_id = int(claims["sub"])
            except (jwt.InvalidTokenError, KeyError, ValueError):
                viewer_id = None
        if viewer_id != post.owner_id:
            raise HTTPException(403, "اجازه دسترسی به این فایل را نداری یا لینک موقت منقضی شده است.")
    if s3:
        try:
            obj = s3.get_object(Bucket=S3_BUCKET, Key=key)
            from fastapi.responses import StreamingResponse
            return StreamingResponse(obj["Body"], media_type=(thumbnail_asset.mime_type if thumbnail_asset else obj.get("ContentType", "application/octet-stream")))
        except (BotoCoreError, ClientError):
            raise HTTPException(404, "فایل پیدا نشد.")
    path = UPLOAD_DIR / key
    if not path.is_file():
        raise HTTPException(404, "فایل پیدا نشد.")
    return FileResponse(path, media_type=thumbnail_asset.mime_type if thumbnail_asset else post.mime_type)


# Register persistent rooms, shared whiteboards and WebSocket collaboration.
import realtime  # noqa: E402,F401
