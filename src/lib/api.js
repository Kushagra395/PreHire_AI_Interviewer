const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, { method = "GET", body, token, timeoutMs = 45000 } = {}) {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  const headers = {
    "Content-Type": "application/json",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    const contentType = response.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await response.json()
      : await response.text();

    if (!response.ok) {
      const detail =
        typeof data === "object" && data !== null && data.detail
          ? data.detail
          : `Request failed with status ${response.status}`;
      throw new ApiError(detail, response.status, data);
    }

    return data;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err?.name === "AbortError") {
      throw new ApiError("The AI backend request timed out. Please try again.", 504);
    }
    throw new ApiError(
      `Cannot reach PreHire backend at ${API_BASE_URL}. Make sure FastAPI is running.`,
      0,
      err
    );
  } finally {
    clearTimeout(timeoutId);
  }
}

export const prehireApi = {
  baseUrl: API_BASE_URL,

  health() {
    return request("/api/health", { method: "GET", timeoutMs: 8000 });
  },

  startInterview(payload, token) {
    return request("/api/interviews/start", {
      method: "POST",
      body: payload,
      token,
    });
  },

  submitInterviewTurn(payload, token) {
    return request("/api/interviews/turn", {
      method: "POST",
      body: payload,
      token,
    });
  },

  completeInterview(payload, token) {
    return request("/api/interviews/complete", {
      method: "POST",
      body: payload,
      token,
    });
  },

  getInterviewSession(sessionId, token) {
    return request(`/api/interviews/${encodeURIComponent(sessionId)}`, {
      method: "GET",
      token,
    });
  },

  evaluateAnswer(payload, token) {
    return request("/api/evaluation/evaluate", {
      method: "POST",
      body: payload,
      token,
    });
  },

  ragSearch(payload, token) {
    return request("/api/evaluation/rag-search", {
      method: "POST",
      body: payload,
      token,
    });
  },

  async uploadResume(file, token, timeoutMs = 45000) {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    const formData = new FormData();
    formData.append("file", file);

    const headers = {};
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }

    try {
      const response = await fetch(`${API_BASE_URL}/api/resumes/upload`, {
        method: "POST",
        headers,
        body: formData,
        signal: controller.signal,
      });

      const contentType = response.headers.get("content-type") || "";
      const data = contentType.includes("application/json")
        ? await response.json()
        : await response.text();

      if (!response.ok) {
        const detail =
          typeof data === "object" && data !== null && data.detail
            ? data.detail
            : `Resume upload failed with status ${response.status}`;
        throw new ApiError(detail, response.status, data);
      }

      return data;
    } catch (err) {
      if (err instanceof ApiError) throw err;
      if (err?.name === "AbortError") {
        throw new ApiError("Resume processing timed out. Please try again.", 504);
      }
      throw new ApiError(
        `Cannot reach PreHire backend at ${API_BASE_URL}. Make sure FastAPI is running.`,
        0,
        err
      );
    } finally {
      clearTimeout(timeoutId);
    }
  },

  deleteResume(resumeId, token) {
    return request(`/api/resumes/${encodeURIComponent(resumeId)}`, {
      method: "DELETE",
      token,
      timeoutMs: 15000,
    });
  },

  listInterviews(token, mockInterviewId = null) {
    const qs = mockInterviewId
      ? `?mock_interview_id=${encodeURIComponent(mockInterviewId)}`
      : "";
    return request(`/api/interviews${qs}`, {
      method: "GET",
      token,
    });
  },

  getFirebaseCustomToken(token) {
    return request("/api/auth/firebase-token", {
      method: "POST",
      token,
      timeoutMs: 15000,
    });
  },
};
