import os
import sys
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
TEMP = Path(tempfile.mkdtemp(prefix="hamkelas-api-test-"))
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-not-for-production"
os.environ["DATABASE_URL"] = "sqlite:///" + str(TEMP / "test.db")
os.environ["UPLOAD_DIR"] = str(TEMP / "uploads")
sys.path.insert(0, str(ROOT))

from main import app  # noqa: E402

client = TestClient(app)


def test_health_check():
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_registration_upload_and_like_toggle():
    registration = client.post(
        "/api/auth/register",
        data={
            "name": "آزمایش کاربر",
            "email": "test@example.com",
            "password": "StrongPass123",
            "account_type": "student",
        },
    )
    assert registration.status_code == 201
    token = registration.json()["access_token"]
    headers = {"Authorization": "Bearer " + token}

    upload = client.post(
        "/api/posts",
        headers=headers,
        data={
            "title": "ویدئوی آزمایشی",
            "description": "تست API",
            "category": "فناوری",
            "kind": "short",
            "visibility": "public",
        },
        files={"file": ("sample.mp4", b"fake-video-content", "video/mp4")},
    )
    assert upload.status_code == 201
    post_id = upload.json()["id"]
    assert upload.json()["author"] == "آزمایش کاربر"

    first_like = client.post(f"/api/posts/{post_id}/like", headers=headers)
    assert first_like.status_code == 200
    assert first_like.json() == {"liked": True, "likes": 1}

    second_like = client.post(f"/api/posts/{post_id}/like", headers=headers)
    assert second_like.status_code == 200
    assert second_like.json() == {"liked": False, "likes": 0}

    feed = client.get("/api/posts", headers=headers)
    assert feed.status_code == 200
    assert feed.json()[0]["id"] == post_id
    assert feed.json()[0]["liked"] is False
