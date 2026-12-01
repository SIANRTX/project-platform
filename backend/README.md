# Hamkelas Python API

FastAPI backend for account registration/login, shared posts, media uploads and per-user likes.

## Run locally

```bash
cd backend
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Health check: `http://localhost:8000/healthz`  
Interactive API docs: `http://localhost:8000/docs`

By default, local development uses SQLite and stores media under `backend/uploads`. For a public deployment, configure PostgreSQL, a strong `SECRET_KEY`, exact frontend origins, and S3-compatible object storage. Do not rely on an ephemeral application filesystem for uploaded media.

## API

- `POST /api/auth/register` — multipart name, email, password, account_type
- `POST /api/auth/login` — multipart email, password
- `GET /api/auth/me` — current account
- `GET /api/posts` — public feed
- `POST /api/posts` — authenticated multipart upload
- `POST /api/posts/{id}/like` — toggle one like per account
- `DELETE /api/posts/{id}` — delete own post
- `GET /api/media/{key}` — local/S3 media proxy

The API is a first backend milestone, not yet a production-complete social network. Before opening public registration widely, add email verification, password reset, rate limiting, moderation/reporting, migrations, backup/restore drills and security review. Configure object storage before accepting real user uploads.
