# PreHire AI Backend (FastAPI)

Server-side backend for **PreHire AI Interviewer**, owning all Gemini API calls, Clerk JWT verification, multi-turn interview state management, rubric evaluation, and NumPy cosine-similarity RAG retrieval.

## Setup

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill in GEMINI_API_KEY (rotated!), CLERK_ISSUER or CLERK_JWKS_URL, and CORS_ORIGINS
```

## Run Server

```bash
source .venv/bin/activate
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Interactive OpenAPI docs: `http://localhost:8000/docs`

## Run Tests

```bash
source .venv/bin/activate
pytest -v
```

## API Endpoints

| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/api/health` | Public | Server, Gemini, Clerk, question bank, and RAG cache status |
| `POST` | `/api/interviews/start` | Clerk JWT | Starts an isolated multi-turn session and returns intro + Q1 |
| `POST` | `/api/interviews/turn` | Clerk JWT | Records answer, retrieves RAG context, returns `follow_up`, `next_question`, or `complete` |
| `POST` | `/api/interviews/complete` | Clerk JWT | Marks session completed and returns summary stats |
| `GET` | `/api/interviews/{session_id}` | Clerk JWT | Loads session state (enforces `session.user_id == jwt.sub`) |
| `POST` | `/api/evaluation/evaluate` | Clerk JWT | Evaluates an answer on a 5-dimension 1–10 rubric (few-shot + RAG-grounded) |
| `POST` | `/api/evaluation/rag-search` | Clerk JWT | Direct cosine-similarity search against the curated 128-question bank |

## Security Notes
- Rotate the previously exposed `VITE_GEMINI_API_KEY` and restrict the new key in Google AI Studio / Cloud Console.
- Keep `GEMINI_API_KEY` strictly in `backend/.env` (never prefixed with `VITE_`).
- Note on Firestore: Clerk auth is **not** bridged to Firebase Auth, so existing client-side Firestore access requires committing a proper server-side migration or Clerk→Firebase custom token bridge before production use.
