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

import main  # noqa: E402
app = main.app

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
        files={"file": ("sample.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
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


def _register_user(email: str, name: str) -> dict:
    response = client.post(
        "/api/auth/register",
        data={"name": name, "email": email, "password": "StrongPass123", "account_type": "student"},
    )
    assert response.status_code == 201
    return response.json()


def test_post_owner_can_edit_and_delete_published_content():
    owner = _register_user("post-owner-edit@example.com", "مالک محتوا")
    other = _register_user("post-other-edit@example.com", "کاربر دیگر")
    owner_headers = {"Authorization": "Bearer " + owner["access_token"]}
    other_headers = {"Authorization": "Bearer " + other["access_token"]}

    upload = client.post(
        "/api/posts",
        headers=owner_headers,
        data={"title": "عنوان اولیه", "description": "متن اولیه", "category": "فناوری", "kind": "short", "visibility": "public"},
        files={"file": ("sample.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
    )
    assert upload.status_code == 201
    post_id = upload.json()["id"]

    denied = client.patch(f"/api/posts/{post_id}", headers=other_headers, data={"title": "تغییر غیرمجاز"})
    assert denied.status_code == 404

    edited = client.patch(
        f"/api/posts/{post_id}",
        headers=owner_headers,
        data={"title": "عنوان ویرایش‌شده", "description": "توضیح تازه", "category": "آموزش و درس", "visibility": "private"},
    )
    assert edited.status_code == 200
    assert edited.json()["title"] == "عنوان ویرایش‌شده"
    assert edited.json()["description"] == "توضیح تازه"
    assert edited.json()["category"] == "آموزش و درس"
    assert edited.json()["visibility"] == "private"

    invalid = client.patch(f"/api/posts/{post_id}", headers=owner_headers, data={"title": "   "})
    assert invalid.status_code == 422

    removed = client.delete(f"/api/posts/{post_id}", headers=owner_headers)
    assert removed.status_code == 200
    assert removed.json()["deleted"] is True


def test_room_and_whiteboard_are_shared_between_accounts():
    host = _register_user("host-room@example.com", "مدرس آزمایشی")
    guest = _register_user("guest-room@example.com", "دانش‌آموز آزمایشی")
    host_headers = {"Authorization": "Bearer " + host["access_token"]}
    guest_headers = {"Authorization": "Bearer " + guest["access_token"]}

    created = client.post("/api/rooms", json={"title": "کلاس چنددستگاهی"}, headers=host_headers)
    assert created.status_code == 201
    room = created.json()
    assert room["boards"]
    code = room["code"]

    joined = client.post(f"/api/rooms/{code}/join", headers=guest_headers)
    assert joined.status_code == 200
    assert {member["id"] for member in joined.json()["members"]} == {
        host["user"]["id"], guest["user"]["id"]
    }

    board = joined.json()["boards"][0]
    assert "strokes" not in board  # room metadata never transfers every page body
    strokes = [{
        "tool": "pen",
        "color": "#123456",
        "size": 4,
        "points": [{"x": 0.1, "y": 0.2}, {"x": 0.8, "y": 0.9}],
    }]
    saved = client.patch(
        f"/api/rooms/{code}/boards/{board['id']}",
        json={"title": "تخته مشترک", "strokes": strokes},
        headers=guest_headers,
    )
    assert saved.status_code == 200
    assert saved.json()["title"] == "تخته مشترک"
    assert "strokes" not in saved.json()

    page = client.get(f"/api/rooms/{code}/boards/{board['id']}", headers=host_headers)
    assert page.status_code == 200
    assert page.json()["strokes"] == strokes
    reopened = client.get(f"/api/rooms/{code}", headers=host_headers)
    assert reopened.status_code == 200
    assert "strokes" not in reopened.json()["boards"][0]

    metadata = client.get(f"/api/rooms/{code}/boards", headers=guest_headers)
    assert metadata.status_code == 200
    assert len(metadata.json()) == 1
    assert "strokes" not in metadata.json()[0]



def test_room_board_batch_and_rich_objects_are_saved_per_page():
    host = _register_user("host-pages@example.com", "مدرس صفحات")
    headers = {"Authorization": "Bearer " + host["access_token"]}
    room = client.post("/api/rooms", json={"title": "کلاس صفحات"}, headers=headers).json()
    code = room["code"]
    pages = client.post(f"/api/rooms/{code}/boards/batch", json={"count": 75, "title_prefix": "PDF"}, headers=headers)
    assert pages.status_code == 201
    assert len(pages.json()) == 75
    assert all("strokes" not in page for page in pages.json())
    page_id = pages.json()[1]["id"]
    rich = [
        {"type": "shape", "shape": "arrow", "tool": "shape", "color": "#123456", "size": 4, "points": [{"x": .1, "y": .2}, {"x": .8, "y": .9}], "groupId": "group-demo-1"},
        {"type": "text", "text": "فرمول", "x": .2, "y": .3, "color": "#123456", "size": 24, "locked": True},
        {"type": "grid", "points": [{"x": .1, "y": .1}, {"x": .9, "y": .9}], "spacing": 30, "axes": True, "color": "#123456", "size": 1, "visible": False},
        {"type": "image", "src": "data:image/jpeg;base64,AA==", "x": .1, "y": .1, "w": .8, "h": .8, "color": "#123456", "size": 1},
    ]
    saved = client.patch(f"/api/rooms/{code}/boards/{page_id}", json={"strokes": rich}, headers=headers)
    assert saved.status_code == 200
    downloaded = client.get(f"/api/rooms/{code}/boards/{page_id}", headers=headers)
    assert downloaded.status_code == 200
    assert [item["type"] for item in downloaded.json()["strokes"]] == ["shape", "text", "grid", "image"]
    saved_objects = downloaded.json()["strokes"]
    assert saved_objects[0]["groupId"] == "group-demo-1"
    assert saved_objects[1]["locked"] is True
    assert saved_objects[2]["visible"] is False


def test_websocket_chat_is_broadcast_to_other_devices():
    host = _register_user("host-ws@example.com", "میزبان")
    guest = _register_user("guest-ws@example.com", "مهمان")
    host_headers = {"Authorization": "Bearer " + host["access_token"]}
    guest_headers = {"Authorization": "Bearer " + guest["access_token"]}
    created = client.post("/api/rooms", json={"title": "آزمایش گفت‌وگوی زنده"}, headers=host_headers)
    code = created.json()["code"]
    assert client.post(f"/api/rooms/{code}/join", headers=guest_headers).status_code == 200

    host_ticket = client.post(f"/api/rooms/{code}/socket-ticket", headers=host_headers).json()["ticket"]
    guest_ticket = client.post(f"/api/rooms/{code}/socket-ticket", headers=guest_headers).json()["ticket"]
    with client.websocket_connect(f"/ws/rooms/{code}?ticket={host_ticket}") as host_socket:
        host_ready = host_socket.receive_json()
        assert host_ready["type"] == "ready"
        with client.websocket_connect(f"/ws/rooms/{code}?ticket={guest_ticket}") as guest_socket:
            guest_ready = guest_socket.receive_json()
            assert guest_ready["type"] == "ready"
            host_socket.receive_json()  # presence update
            host_socket.send_json({"type": "chat", "text": "سلام از دستگاه اول"})
            host_message = host_socket.receive_json()
            guest_message = guest_socket.receive_json()
            assert host_message["type"] == guest_message["type"] == "chat"
            assert host_message["message"]["text"] == "سلام از دستگاه اول"
            assert guest_message["message"]["text"] == "سلام از دستگاه اول"



def test_private_posts_are_visible_only_in_owner_feed_and_feed_is_paginated():
    owner = _register_user("private-owner@example.com", "مالک خصوصی")
    other = _register_user("private-viewer@example.com", "بازدیدکننده")
    owner_headers = {"Authorization": "Bearer " + owner["access_token"]}
    other_headers = {"Authorization": "Bearer " + other["access_token"]}

    public = client.post(
        "/api/posts",
        headers=owner_headers,
        data={"title": "محتوای عمومی", "kind": "short", "visibility": "public"},
        files={"file": ("public.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
    )
    private = client.post(
        "/api/posts",
        headers=owner_headers,
        data={"title": "محتوای خصوصی", "kind": "short", "visibility": "private"},
        files={"file": ("private.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
    )
    assert public.status_code == private.status_code == 201

    public_feed = client.get("/api/posts?limit=1&offset=0", headers=other_headers)
    assert public_feed.status_code == 200
    assert len(public_feed.json()) == 1
    assert all(item["visibility"] == "public" for item in public_feed.json())
    assert all(item["id"] != private.json()["id"] for item in client.get("/api/posts", headers=other_headers).json())

    own_feed = client.get("/api/posts/mine", headers=owner_headers)
    assert own_feed.status_code == 200
    assert {item["id"] for item in own_feed.json()} >= {public.json()["id"], private.json()["id"]}
    assert client.get("/api/posts/mine", headers=other_headers).json() == []
    assert client.get("/api/posts/mine").status_code == 401


def test_private_media_uses_owner_scoped_expiring_url():
    owner = _register_user("private-media-owner@example.com", "مالک فایل")
    other = _register_user("private-media-other@example.com", "کاربر دیگر")
    owner_headers = {"Authorization": "Bearer " + owner["access_token"]}
    other_headers = {"Authorization": "Bearer " + other["access_token"]}
    created = client.post(
        "/api/posts",
        headers=owner_headers,
        data={"title": "ویدئوی خصوصی", "kind": "short", "visibility": "private"},
        files={"file": ("private.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
    )
    assert created.status_code == 201
    media_url = created.json()["media_url"]
    assert "?access=" in media_url
    path = media_url.split("?", 1)[0]
    query = media_url.split("?", 1)[1]
    assert client.get(path + "?" + query).status_code == 200
    assert client.get(path, headers=other_headers).status_code == 403
    assert client.get(path).status_code == 403


def test_thumbnail_upload_is_saved_and_removed_with_post():
    user = _register_user("thumbnail-owner@example.com", "مالک تصویر")
    headers = {"Authorization": "Bearer " + user["access_token"]}
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
    created = client.post(
        "/api/posts",
        headers=headers,
        data={"title": "ویدئوی دارای تصویر", "kind": "short", "visibility": "public"},
        files={
            "file": ("sample.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4"),
            "thumbnail": ("cover.png", png, "image/png"),
        },
    )
    assert created.status_code == 201
    thumbnail_url = created.json()["thumbnail_url"]
    assert thumbnail_url
    assert client.get(thumbnail_url).status_code == 200
    removed = client.delete(f"/api/posts/{created.json()['id']}", headers=headers)
    assert removed.status_code == 200
    assert client.get(thumbnail_url).status_code == 404


def test_upload_rejects_spoofed_video_mime_type():
    user = _register_user("spoof-upload@example.com", "کاربر آزمایشی")
    headers = {"Authorization": "Bearer " + user["access_token"]}
    response = client.post(
        "/api/posts",
        headers=headers,
        data={"title": "فایل نامعتبر", "kind": "short", "visibility": "public"},
        files={"file": ("fake.mp4", b"this is not a video", "video/mp4")},
    )
    assert response.status_code == 415


def test_server_comments_and_follow_relationships():
    author = _register_user("social-author@example.com", "نویسنده")
    follower = _register_user("social-follower@example.com", "دنبال‌کننده")
    author_headers = {"Authorization": "Bearer " + author["access_token"]}
    follower_headers = {"Authorization": "Bearer " + follower["access_token"]}
    post = client.post(
        "/api/posts",
        headers=author_headers,
        data={"title": "پست برای نظر", "kind": "short", "visibility": "public"},
        files={"file": ("sample.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
    )
    assert post.status_code == 201
    post_id = post.json()["id"]

    created_comment = client.post(
        f"/api/posts/{post_id}/comments",
        headers=follower_headers,
        json={"body": "توضیح مفید بود"},
    )
    assert created_comment.status_code == 201
    assert created_comment.json()["body"] == "توضیح مفید بود"
    assert client.get(f"/api/posts/{post_id}/comments", headers=author_headers).json()[0]["author"] == "دنبال‌کننده"

    denied_delete = client.delete(f"/api/comments/{created_comment.json()['id']}", headers=author_headers)
    assert denied_delete.status_code == 200  # post owner may moderate comments on their own post

    follow = client.post(f"/api/users/{author['user']['id']}/follow", headers=follower_headers)
    assert follow.status_code == 200 and follow.json()["following"] is True
    assert client.get("/api/users/me/following", headers=follower_headers).json() == [author["user"]["id"]]
    unfollow = client.post(f"/api/users/{author['user']['id']}/follow", headers=follower_headers)
    assert unfollow.status_code == 200 and unfollow.json()["following"] is False
    assert client.post(f"/api/users/{follower['user']['id']}/follow", headers=follower_headers).status_code == 422


def test_server_reports_require_admin_and_can_hide_content(monkeypatch):
    main.ADMIN_EMAILS = {"moderator@example.com"}
    author = _register_user("report-author@example.com", "نویسنده")
    reporter = _register_user("reporter@example.com", "گزارش‌دهنده")
    admin_response = client.post(
        "/api/auth/register",
        data={"name": "مدیر سامانه", "email": "moderator@example.com", "password": "StrongPass123", "account_type": "student"},
    )
    assert admin_response.status_code == 201
    assert admin_response.json()["user"]["type"] == "admin"
    author_headers = {"Authorization": "Bearer " + author["access_token"]}
    reporter_headers = {"Authorization": "Bearer " + reporter["access_token"]}
    admin_headers = {"Authorization": "Bearer " + admin_response.json()["access_token"]}
    post = client.post(
        "/api/posts",
        headers=author_headers,
        data={"title": "محتوای گزارش‌شده", "kind": "short", "visibility": "public"},
        files={"file": ("sample.mp4", b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2", "video/mp4")},
    )
    assert post.status_code == 201
    post_id = post.json()["id"]
    report = client.post(
        f"/api/posts/{post_id}/reports",
        headers=reporter_headers,
        json={"reason": "spam", "details": "تبلیغ نامرتبط"},
    )
    assert report.status_code == 201
    assert client.post(f"/api/posts/{post_id}/reports", headers=reporter_headers, json={"reason": "spam"}).status_code == 409
    assert client.get("/api/admin/reports", headers=reporter_headers).status_code == 403
    pending = client.get("/api/admin/reports", headers=admin_headers)
    assert pending.status_code == 200 and pending.json()[0]["id"] == report.json()["id"]
    reviewed = client.patch(
        f"/api/admin/reports/{report.json()['id']}",
        headers=admin_headers,
        json={"status": "reviewed", "hide_post": True},
    )
    assert reviewed.status_code == 200 and reviewed.json()["post_hidden"] is True
    assert all(item["id"] != post_id for item in client.get("/api/posts").json())



def test_whiteboard_ai_requires_authentication_and_server_key(monkeypatch):
    monkeypatch.setattr(main, "OPENAI_API_KEY", "")
    response = client.post(
        "/api/ai/whiteboard-assist",
        json={"action": "explain", "question": "این فرمول چیست؟"},
    )
    assert response.status_code == 401

    user = _register_user("ai-disabled@example.com", "کاربر هوش مصنوعی")
    headers = {"Authorization": "Bearer " + user["access_token"]}
    unavailable = client.post(
        "/api/ai/whiteboard-assist",
        headers=headers,
        json={"action": "explain", "question": "این فرمول چیست؟"},
    )
    assert unavailable.status_code == 503
    assert "پیکربندی" in unavailable.json()["detail"]


def test_whiteboard_ai_text_response_uses_authenticated_request(monkeypatch):
    user = _register_user("ai-enabled@example.com", "کاربر هوش مصنوعی")
    headers = {"Authorization": "Bearer " + user["access_token"]}
    monkeypatch.setattr(main, "OPENAI_API_KEY", "test-openai-key")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"choices": [{"message": {"content": "برای حل، ابتدا دو طرف معادله را ساده می‌کنیم."}}]}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            assert url == "https://api.openai.com/v1/chat/completions"
            assert headers["Authorization"] == "Bearer test-openai-key"
            assert json["model"] == main.OPENAI_MODEL
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeAsyncClient)
    response = client.post(
        "/api/ai/whiteboard-assist",
        headers=headers,
        json={"action": "solve", "question": "معادله ۲x+۴=۱۰ را حل کن."},
    )
    assert response.status_code == 200
    assert response.json()["action"] == "solve"
    assert "معادله" in response.json()["answer"]


def test_whiteboard_ai_graph_response_is_validated(monkeypatch):
    user = _register_user("ai-graph@example.com", "کاربر نمودار")
    headers = {"Authorization": "Bearer " + user["access_token"]}
    monkeypatch.setattr(main, "OPENAI_API_KEY", "test-openai-key")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            import json
            graph = {
                "equation": "y = x²",
                "explanation": "نمودار سهمی رو به بالاست.",
                "x_min": -2, "x_max": 2, "y_min": 0, "y_max": 4,
                "points": [{"x": -2, "y": 4}, {"x": 0, "y": 0}, {"x": 2, "y": 4}],
            }
            return {"choices": [{"message": {"content": json.dumps(graph)}}]}

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers, json):
            assert json["response_format"] == {"type": "json_object"}
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeAsyncClient)
    response = client.post(
        "/api/ai/whiteboard-assist",
        headers=headers,
        json={"action": "graph", "question": "y=x^2"},
    )
    assert response.status_code == 200
    assert response.json()["graph"]["equation"] == "y = x²"
    assert len(response.json()["graph"]["points"]) == 3


def test_whiteboard_ai_rejects_invalid_image_and_graph_prompt(monkeypatch):
    user = _register_user("ai-invalid@example.com", "کاربر آزمون")
    headers = {"Authorization": "Bearer " + user["access_token"]}
    monkeypatch.setattr(main, "OPENAI_API_KEY", "test-openai-key")

    invalid_image = client.post(
        "/api/ai/whiteboard-assist",
        headers=headers,
        json={"action": "explain", "image_data_url": "data:text/html;base64,SGVsbG8="},
    )
    assert invalid_image.status_code == 422

    missing_function = client.post(
        "/api/ai/whiteboard-assist",
        headers=headers,
        json={"action": "graph"},
    )
    assert missing_function.status_code == 422
