// NOTE: Direct browser-side Gemini API usage (VITE_GEMINI_API_KEY) has been removed
// for security. All Gemini requests now go through the FastAPI backend via `@/lib/api`.
// See backend/README.md for server-side GEMINI_API_KEY setup and rotation guidance.
export const GEMINI_MOVED_TO_BACKEND = true;
