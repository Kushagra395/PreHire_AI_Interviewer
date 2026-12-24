# PreHire AI Upgrade — Implementation Log

## Phase 0 — Pre-Implementation Safety
- **Date:** 2026-12-23
- **Starting branch:** `master` (untracked macOS Finder bookmark files preserved untouched: `MySQL Workbench community-8.0.43`, `mysql-9.4.0-macos15-arm64`)
- **Base commit hash:** `c4d146c87e75a72efc2a7da79c7d808704e16b73`
- **Upgrade branch:** `feature/ai-platform-upgrade`
- **Deployment config:** `vercel.json` (SPA catch-all rewrite to `/index.html`).
- **Environment variables found in root `.env` (names only, no values printed):**
  - `VITE_CLERK_PUBLISHABLE_KEY`
  - `CLERK_SECRET_KEY` (unprefixed; not bundled by Vite, should be removed from frontend repo)
  - `VITE_FIREBASE_API_KEY`, `VITE_FIREBASE_AUTH_DOMAIN`, `VITE_FIREBASE_PROJECT_ID`, `VITE_FIREBASE_STORAGE_BUCKET`, `VITE_FIREBASE_MESSAGING_SENDER_ID`, `VITE_FIREBASE_APP_ID`, `VITE_FIREBASE_MEASUREMENT_ID` (leading whitespace present in existing `.env`)
  - `VITE_GEMINI_API_KEY` (previously exposed in browser bundle — **MUST be rotated and restricted in Google AI Studio / Cloud Console**)
- **Python runtime:** Python 3.12 (`/usr/local/bin/python3.12`) in `backend/.venv`.

## Phase 1 — FastAPI Backend Foundation
Created:
- `backend/requirements.txt`
- `backend/pyproject.toml`
- `backend/.env.example`
- `backend/README.md`
- `backend/app/config.py` (Pydantic Settings, CORS, JWT, Gemini, RAG, rate limits)
- `backend/app/schemas.py` (strict Pydantic v2 models for all requests, responses, state, rubric, RAG)
- `backend/app/auth.py` (Clerk RS256 JWT verification via `PyJWT` + `PyJWKClient`)
- `backend/app/services/gemini_service.py` (stateless official `google-genai` SDK wrapper, no global chat session, `response_schema`, bounded retries, timeout, safe `extract_json_object`)
- `backend/app/dependencies.py`
- `backend/app/routers/health.py`, `interviews.py`, `evaluation.py`
- `backend/app/main.py` (FastAPI app, CORS, single-process sliding-window rate limiter, structured exception handler)

## Phase 2 — Real Multi-Turn AI Interviewer
Created:
- `backend/app/services/interview_service.py`
  - Isolated per-session state persisted in `backend/app/data/sessions/{session_id}.json`
  - Enforces `session.user_id == jwt.sub` (HTTP 403 cross-user protection)
  - State machine guards: max 1 follow-up per main question, max main questions limit, duplicate question overlap check, HTTP 409 on completed sessions
  - Structured Gemini response (`GeminiTurnDecision`: `follow_up`, `next_question`, `complete`)
  - RAG context injected on session start and every turn

## Phase 3 — Rubric-Based Evaluation Service
Created:
- `backend/app/services/evaluation_service.py`
  - 5-dimension 1–10 rubric (`technical_correctness`, `conceptual_understanding`, `depth`, `clarity`, `communication`)
  - Deterministic Python `overall_score` calculation (prevents LLM arithmetic drift)
  - 2 concrete few-shot calibration examples
  - Grounded in retrieved RAG reference concepts
  - Removes fake webcam scoring bias completely
  - Concise, explainable `reasoning_summary` (no raw private CoT exposed)

## Phase 4 — Curated Question Bank & Real NumPy RAG
Created:
- `backend/app/data/question_bank.json`: **128 curated questions** across 16 topics (8 each: Python, JavaScript, React, Node.js, SQL, DBMS, Operating Systems, Computer Networks, OOP, Data Structures, Algorithms, Machine Learning, Generative AI, LLMs, RAG, System Design)
- `backend/app/services/embedding_service.py`: text preprocessing, SHA-256 content+model fingerprinting, persistent `.npz` + `.json` disk cache
- `backend/app/services/rag_service.py`: vectorized NumPy cosine similarity with zero-norm & dimension-mismatch guards, top-K retrieval with optional topic filter, prompt formatting
- `backend/scripts/build_embeddings.py`: free-tier-aware batch builder script
- Verified live embedding model: **`gemini-embedding-001` works (dim = 3072)**; `text-embedding-004` returns 404 NOT_FOUND on v1.
- Note: Free-tier quota for `gemini-embedding-001` is 100 embed items/minute (handled in `build_embeddings.py`).

## Phase 5 & 6 — Frontend Integration & Audit Bug Fixes
Created:
- `src/lib/api.js` (authenticated fetch wrapper sending Clerk Bearer JWT to `VITE_API_BASE_URL`)
- `.env.example`

Modified:
- `src/scripts/index.js` — removed all client-side `VITE_GEMINI_API_KEY` usage
- `vite.config.js` — replaced `__dirname` with `fileURLToPath` (fixes ESLint error)
- `eslint.config.js` — ignored JSX member identifier `motion`
- `src/Layouts(routes)/LayoutRoutes.jsx` — removed stray `/interview/feedback/` literal text
- `src/Layouts(routes)/HomeLayout.jsx` — mounted `<AuthHandler />`
- `src/Pages/LoginPage.jsx` & `src/Pages/SignUpPage.jsx` — fixed Clerk v5 redirects & prop casing (`fallbackRedirectUrl="/interviews"`, `signInUrl`, `signUpUrl`)
- `src/Pages/CreateEditPage.jsx` — fixed `"interviews"` → `"mockinterviews"`, removed unused `useParams`
- `src/Pages/DeleteInterview.jsx` — fixed `"mockInterviews"` → `"mockinterviews"`
- `src/Pages/EditMockInterview.jsx` — added `userId` ownership check & error handling
- `src/Pages/MainInterviewPage.jsx` — imported `LoaderPage`, initialized `isLoading = true`, added ownership check, updated privacy note (preview-only webcam)
- `src/Pages/StartInterviewQuestions.jsx` — initialized `isLoading = true`, added ownership check, passed full `interview` object to `QuestionForm`
- `src/Pages/HomePage.jsx` — hoisted `WORDS` constant (fixes hook deps warning)
- `src/Pages/FeedbackPage.jsx` — fixed render-time `navigate()`, fixed wrong toast message, fixed `userId` dep, safe numeric parsing, added 5-dimension rubric averages/cards, strengths, improvements, reasoning summary, RAG reference badges; backward compatible with legacy records
- `src/components/toot-tipButton.jsx` — fixed `<TooltipTrigger asChild>`, accepted `disabled`/`disbaled`, replaced fullscreen `<LoaderPage />` in tooltip with text
- `src/components/BreadCrumsCustom.jsx` — switched `<BreadcrumbLink href>` to React Router `<Link>`
- `src/components/Header.jsx` — removed invalid `mode="modal"` on `<Link>`
- `src/components/SaveModal.jsx` — wired dynamic `title`, `description`, `confirmLabel`
- `src/components/InterviewPin.jsx` — added confirmation modal + cascade delete of linked `userAnswers`
- `src/components/FormMockInterview.jsx` — removed client Gemini call, added `interviewType` & `maxQuestions` fields, fixed `isSubmitted` lock, wired Delete button with confirmation & cascade delete
- `src/components/RecordAnswer.jsx` — added text answer fallback, clear recording states & mic error display, transcript sync fix, reset fix, duplicate-submission prevention, removed fake webcam scoring prompt
- `src/components/QuestionForm.jsx` — genuine multi-turn conversational UI with progress bar, topic/difficulty/follow-up badges, RAG grounding chips, TTS cleanup, conversation history panel, End Interview button, and optional legacy saved-questions fallback

## Phase 7 — Verification Results
- Backend PyTest: **18 passed, 0 failed, 0 warnings** (`backend/.venv/bin/pytest -v`)
- Frontend ESLint: **0 errors, 4 warnings** (stock shadcn `react-refresh/only-export-components`)
- Frontend Production Build: **Succeeded** (`vite build` in 3.76s)
- Bundle Secret Check: **CLEAN** (no `VITE_GEMINI_API_KEY` in `dist/` or active `src/` code)
- Live Gemini RAG Embeddings Cache: **Built & Verified** — 128 embeddings (`dim=3072`) persisted in `backend/app/data/embeddings_cache.npz` via `gemini-embedding-001`
- Live End-to-End Smoke Test (`gemini-2.5-flash` + cached `gemini-embedding-001`): **PASSED**
  - RAG retrieval (`cache_used=True`): `react-001` (sim=0.7815), `llm-008` (sim=0.7550), `rag-006` (sim=0.7463), `sql-002` (sim=0.7861)
  - Multi-turn `start_session` + `process_turn`: correctly detected off-topic answer, emitted `action: "follow_up"`, `is_follow_up: True` with contextual follow-up on Python `yield`
  - Rubric `evaluate`: auto-retried after a transient live Gemini `503 UNAVAILABLE`, returned validated 5-dim scores (`tech=2.0, concept=2.0, depth=1.0, clarity=5.0, comm=5.0, overall=3.0`) grounded by `py-003` (`sim=0.7993`)
  - Smoke-test session file cleaned up afterwards

## Phase 3 — End-to-End Integration Audit
- Found `backend/.env` does **not** exist yet (required before user starts backend manually).
- Derived & verified Clerk issuer JWKS endpoint: `https://rapid-chow-4.clerk.accounts.dev/.well-known/jwks.json` (HTTP 200, 2 RSA RS256 keys).
- Verified Vite `loadEnv()` trims leading whitespace on all 7 `VITE_FIREBASE_*` keys.
- Fixed in [QuestionForm.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/QuestionForm.jsx):
  - React StrictMode double-start guard (`initializedForIdRef`) preventing duplicate `POST /api/interviews/start` calls
  - Session persistence & resume across browser refresh (`sessionStorage` → `GET /api/interviews/{session_id}`)
  - Explicit null Clerk `getToken()` checks on submit/end/legacy calls
  - Honest completion toast text & warning toast if `completeInterview` fails
- Fixed in [RecordAnswer.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/RecordAnswer.jsx):
  - Guarded `stopSpeechToText()` on `questionKey` change with `isRecordingRef`
- Verified post-fix: `npm run lint` (0 errors, 4 shadcn warnings), `npm run build` (succeeded in 3.95s), `pytest` (18/18 passed).
- Live FastAPI HTTP checks (`127.0.0.1:8000` with ephemeral env): `/api/health` returned all true flags, CORS preflight from `http://localhost:5173` returned 200 allowing `Authorization`, all 6 protected endpoints returned 401 without token & on malformed JWT.
- Live `AI Engineer Intern` multi-turn simulation: start → contextual topic pivot (`next_question` to RAG) → simulated refresh (`load_session`, exact state match) → targeted follow-up (`follow_up`, `is_follow_up=True`) → 5-dim rubric eval (`overall=3.2`) → `complete_session` (`total_q=3, total_a=2`).
- Browser automation check: **blocked** (Chrome DevTools remote debugging not enabled — `DevToolsActivePort` not found). Interactive Clerk login, Firestore browser writes, and microphone hardware STT remain to be executed by the user once `backend/.env` is created.

## Phase 3.1 — Clerk-to-FastAPI 401 Investigation & Fix
- **Exact root cause confirmed:**
  1. `auth.py` lumped `PyJWKClientConnectionError` and `PyJWKClientError` (neither inherits from `InvalidTokenError`) into a generic `except Exception:` returning `401 "Could not verify authentication token."`.
  2. Live repro against the already-running `localhost:8000` uvicorn process returned `401 "Could not verify authentication token."` even for a JWT carrying Clerk's **real** `kid` (`ins_2vSFCxunWR2UjXRwM2tZe95PMyV`), whereas a fresh uvicorn process with the exact same `backend/.env` successfully fetched JWKS and matched the key (proving the running worker held a stale cached `get_settings()` / `_jwks_clients` state from before `backend/.env` finished updating, or a failed JWKS client configuration).
  3. Verified frontend `VITE_CLERK_PUBLISHABLE_KEY` (`rapid-chow-4.clerk.accounts.dev`) matches `backend/.env` `CLERK_ISSUER` exactly, local clock skew is only `0.89s`, and standard Clerk `getToken()` requires **no** custom JWT template.
- **Fixes applied:**
  - [auth.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/auth.py): explicit `certifi` SSL context, `User-Agent` header, `timeout=10`, `leeway=10`, explicit `verify_signature`/`verify_exp`/`verify_nbf`, and granular exception handling (`PyJWKClientConnectionError` → 503, `PyJWKClientError` → 401 key mismatch, `ExpiredSignatureError` → 401 expired, `InvalidIssuerError` → 401 issuer mismatch, zero JWT logging).
  - [QuestionForm.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/QuestionForm.jsx): wait for `isLoaded && isSignedIn` from `useAuth()` before fetching `getToken()` / starting session.
  - [test_api_and_auth.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/tests/test_api_and_auth.py): added real ephemeral RSA-2048 JWT tests (valid RS256 with `nbf` leeway, expired, wrong signature, wrong issuer, wrong `azp`, JWKS 503, key mismatch 401).
- **Verified:** reloading `localhost:8000` flipped real-`kid` probe from `"Could not verify authentication token."` to `"Invalid or expired authentication token."` (JWKS fetched & signature verified!) and wrong-`kid` probe to `"Token signing key does not match the configured Clerk issuer."`. PyTest: **21/21 passed**, ESLint: **0 errors, 4 warnings**, Vite build: **passed**. Real signed-in browser click remains to be verified by the user (Chrome DevTools remote debugging unavailable).

## Phase 3.2 — Generation Model Migration to `gemini-3.5-flash-lite`
- Reason: `gemini-2.5-flash` returned `404 NOT_FOUND: models/gemini-2.5-flash is no longer available to new users` for the user's new Google AI Studio key.
- Changed default `gemini_model` from `gemini-2.5-flash` to `gemini-3.5-flash-lite` in:
  - [config.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/config.py)
  - [backend/.env.example](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/.env.example)
  - [test_api_and_auth.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/tests/test_api_and_auth.py)
- Preserved `gemini-embedding-001` and existing 128 × 3072 `embeddings_cache.npz` unchanged (no Clerk or Firebase changes, no frontend Gemini key).
- **Live free-tier API verification (using configured `backend/.env` key, no billing enabled):**
  - `models/gemini-3.5-flash-lite` listed as available with `generateContent`
  - Plain generation (`Reply with exactly: OK`): **PASSED** (`'OK'`)
  - Structured JSON (`GeminiTurnDecision`): **PASSED**
  - Structured JSON (`GeminiEvaluationPayload`): **PASSED**
  - No SDK changes needed; free-tier access confirmed working.

## Phase 4 — Interview UX & Blind Evaluation Flow Polish
- [QuestionForm.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/QuestionForm.jsx):
  - Removed all mid-interview evaluation scores, toasts containing scores, and score badges from Session History (kept evaluation saved internally in Firestore `userAnswers` for `FeedbackPage` only).
  - Session History now displays only question label (`Q#` or `Follow-up`), topic, interviewer question, candidate answer, and `Saved`/`Follow-up` badge.
  - Added synchronous `submittingRef` mutex to prevent duplicate answer submissions while Gemini is processing.
  - Fixed progress bar to move monotonically forward (no longer steps backward on follow-up questions: `(main_questions_asked - 1 + (is_follow_up ? 0.5 : 0)) / max_main_questions`).
  - Added clear inline loading banner while saving answer & preparing next question.
  - Added early-end confirmation modal (`SaveModal`) when clicking `End Interview` mid-session, stating exact answered vs remaining main question counts.
  - Completion screen shows `End Interview & View Feedback` button.
- [RecordAnswer.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/RecordAnswer.jsx):
  - Renamed submit button to `Save Answer & Next` and loading text to `Saving & Preparing Next...`.
  - Preserved text input fallback, browser STT, TTS, and preview-only webcam.
- [FeedbackPage.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/Pages/FeedbackPage.jsx):
  - Updated rubric label `Technical Correctness` → `Technical Accuracy` (all 5 dimensions, strengths, improvements, ideal answers, evaluation summary, and RAG references display after completion and persist across refresh).
- [interview_service.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/services/interview_service.py):
  - Added single automatic retry when Gemini drafts a near-duplicate question (`overlap >= 0.80`) on either `follow_up` or `next_question`.
- [test_interviews.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/tests/test_interviews.py):
  - Added `test_duplicate_question_triggers_single_retry`.
- **Verification:** PyTest **22/22 passed**, ESLint **0 errors, 4 warnings**, Vite build **succeeded (5.35s)**, live `gemini-3.5-flash-lite` interview simulation passed. Full interactive browser verification of the updated UX remains for the user in Chrome.

## Phase 5 — Resume-Aware Personalised Interviews
- Added deps: `pypdf>=5.1.0`, `python-multipart>=0.0.12` in [requirements.txt](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/requirements.txt).
- **Backend created:**
  - [resume_service.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/services/resume_service.py) — in-memory PDF validation (`.pdf` + MIME + `%PDF-` magic bytes, 5 MB cap, 15-page cap, encrypted/corrupt/scanned checks, sanitized filenames, zero raw text logging), `gemini-3.5-flash-lite` structured extraction (`temperature=0.0`, anti-hallucination prompt), owner-scoped ephemeral JSON profiles (24h TTL, **no raw PDF or raw text saved**).
  - [resumes.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/resumes.py) — `POST /api/resumes/upload`, `GET /api/resumes/{resume_id}`, `DELETE /api/resumes/{resume_id}` (all Clerk JWT protected, 403 cross-user guard).
  - [test_resumes.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/tests/test_resumes.py) — covers auth 401, invalid/spoofed/empty/oversized/scanned PDFs, valid extraction & dedupe, path traversal sanitization, no raw text persisted, resume-aware RAG, balanced interview prompt injection, eval context injection, and 403 ownership checks.
- **Backend modified:** [config.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/config.py), [schemas.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/schemas.py) (removed nested `max_length` constraints from `GeminiResumeExtraction` after live Gemini 400 schema-state catch; caps enforced post-validation in Python), [dependencies.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/dependencies.py), [main.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/main.py) (added `DELETE` to CORS + router), [interviews.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/interviews.py), [evaluation.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/evaluation.py), [interview_service.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/services/interview_service.py), [evaluation_service.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/services/evaluation_service.py), [conftest.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/tests/conftest.py).
- **Frontend modified:** [api.js](file:///Users/kushagramalviya/AI-INTERVIEWER/src/lib/api.js) (`uploadResume`, `deleteResume`), [FormMockInterview.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/FormMockInterview.jsx) (optional PDF upload, client validation, lightweight metadata only in Firestore, never `localStorage`), [QuestionForm.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/QuestionForm.jsx) (passes `resume_id`, `Resume-aware` badge), [InterviewPin.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/InterviewPin.jsx) (`Resume-aware` badge + cleanup on delete).
- **Verification:** PyTest **25/25 passed, 0 warnings** (`1.09s`), ESLint **0 errors, 4 warnings**, Vite build **succeeded (5.12s)**. Live PDF end-to-end test (`gemini-3.5-flash-lite` + cached 3072-dim `gemini-embedding-001`) extracted languages/tools/skills/projects/experience accurately, retrieved `rag-001` (`0.6944`), `rag-007` (`0.6908`), `sd-008` (`0.6856`), `rag-004` (`0.6778`), ran balanced start + contextual follow-up (`main=1`) + resume-aware eval (`overall=2.2`), and cleaned up temp files. Interactive browser upload with your own real PDF remains to be tested in Chrome.

## Phase 6 — Production-Grade Persistence and Security
- **Audit findings:** Firebase Admin credentials (`FIREBASE_CREDENTIALS_PATH` / `FIREBASE_SERVICE_ACCOUNT_JSON`) and `firebase` CLI are not present in this environment. Existing local data found: 3 interview session JSONs and 1 resume profile JSON.
- **Persistent repository architecture created:**
  - [base.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/storage/base.py) — abstract `SessionStore` & `ResumeStore` interfaces.
  - [sqlite_store.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/storage/sqlite_store.py) — thread-safe ACID SQLite (WAL mode) database at `backend/app/data/prehire.db` with indexed `user_id` and `expires_at_epoch`, idempotent `ON CONFLICT DO UPDATE` upserts, and expired-resume cleanup.
  - [firestore_store.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/storage/firestore_store.py) — optional Firebase Admin Firestore adapter (`interviewSessions`, `resumeProfiles`) selected via `STORAGE_BACKEND=firestore`.
  - [factory.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/storage/factory.py) — backend selector (`sqlite` default, `firestore` explicit).
  - [migrate_json_to_db.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/scripts/migrate_json_to_db.py) — idempotent migration script preserving original JSON backups untouched.
- **Security & auth bridge created/updated:**
  - [auth_bridge.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/auth_bridge.py) — `POST /api/auth/firebase-token` (verified Clerk JWT → Firebase custom token for `jwt.sub`; returns 503 honestly when Admin creds are unset).
  - [firestore.rules](file:///Users/kushagramalviya/AI-INTERVIEWER/firestore.rules) & [firebase.json](file:///Users/kushagramalviya/AI-INTERVIEWER/firebase.json) — strict owner-scoped rules (`users`, `mockinterviews`, `userAnswers`), immutable `userId` on update, client deny on `interviewSessions`/`resumeProfiles`, catch-all deny. **Status: committed in repo, NOT YET deployed to Firebase.**
  - [firebaseConfig.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/config/firebaseConfig.jsx) — exports `auth`.
  - [AuthHandler.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/Handlers/AuthHandler.jsx) — opt-in Clerk→Firebase bridge (`VITE_FIREBASE_AUTH_BRIDGE_ENABLED=true`).
  - [CreateEditPage.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/Pages/CreateEditPage.jsx) — added `userId` ownership check.
  - [interviews.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/interviews.py) — added `GET /api/interviews` (lists strictly current user's sessions).
  - [health.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/health.py) — reports `storage_backend`, `firebase_admin_configured`, `persisted_sessions_count`, `persisted_resumes_count`.
- **Actual migration executed (twice for idempotency):** `sessions=3, resumes=1` migrated into `backend/app/data/prehire.db`; source JSON backups untouched; zero duplicates on second run.
- **Verification:** PyTest **34/34 passed, 0 warnings** (`1.62s`), ESLint **0 errors, 4 warnings**, Vite build **succeeded (4.10s)**, live `localhost:8000` health confirms `storage_backend: "sqlite"`, `persisted_sessions_count: 3`, `persisted_resumes_count: 1`, and `401` on `/api/auth/firebase-token` & `GET /api/interviews` without auth.

## P0 Fix — Interview Completion & Feedback Navigation
- **Root cause proven from SQLite (`prehire.db`):**
  - `sess_d68ca7e5a73644b4` (`completed` `05:03:59.98`) → `sess_afc4a636b8984545` started (`05:04:03.46`, Q1/2)
  - `sess_afc4a636b8984545` (`completed` `05:04:59.59`) → `sess_7ada90b6700846d7` started (`05:05:03.22`, Q1/2)
  - `QuestionForm.jsx` called `clearStoredSession(interview.id)` immediately upon completion AND `initOrResumeAdaptiveSession()` only resumed `in_progress` sessions from `sessionStorage` without checking SQLite for existing sessions — so any remount/refresh/revisit after completion immediately spawned a brand-new `Q1` session.
  - `FeedbackPage` URL did not carry `?session=<session_id>`, mixing answers across multiple attempts.
- **Fixes applied:**
  - [interview_service.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/services/interview_service.py) & [interviews.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/app/routers/interviews.py): added optional `mock_interview_id` filter to `GET /api/interviews` (strictly scoped to `current_user.user_id`).
  - [api.js](file:///Users/kushagramalviya/AI-INTERVIEWER/src/lib/api.js): `listInterviews(token, mockInterviewId)`.
  - [QuestionForm.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/components/QuestionForm.jsx): keeps `session_id` in `sessionStorage` on completion; on mount/refresh/revisit, recovers either `in_progress` OR `completed` session from `sessionStorage` or `GET /api/interviews?mock_interview_id=...` (never auto-starts Q1 unless no session exists or user explicitly clicks `Practice Another Session`); navigates to `/interview/feedback/${interview.id}?session=${session_id}` after ensuring SQLite completion status.
  - [FeedbackPage.jsx](file:///Users/kushagramalviya/AI-INTERVIEWER/src/Pages/FeedbackPage.jsx): reads `?session=` query param to scope evaluation to that exact session (falling back cleanly to all answers for legacy docs lacking `sessionId`, plus a `Show All Attempts` toggle).
  - [test_persistence_and_security.py](file:///Users/kushagramalviya/AI-INTERVIEWER/backend/tests/test_persistence_and_security.py): added `test_list_sessions_filters_by_mock_interview_id_and_preserves_completed`.
- **Verification:** PyTest **35/35 passed, 0 warnings** (`1.31s`), ESLint **0 errors, 4 warnings**, Vite build **succeeded (4.53s)**, live backend `GET /api/interviews?mock_interview_id=x` returns `401` unauthenticated. Existing SQLite data untouched. Browser click-through required by user (Chrome remote debugging unavailable).
