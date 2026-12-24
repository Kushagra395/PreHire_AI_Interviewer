import json
import logging
import re
import time
from typing import Any, List, Optional, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel, ValidationError

from app.config import Settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class GeminiServiceError(Exception):
    """Raised when Gemini fails after retries or returns invalid structured output."""


def extract_json_object(raw_text: str) -> str:
    """Safely extract a JSON object/array string without corrupting inner words like 'json'."""
    if not raw_text or not raw_text.strip():
        raise GeminiServiceError("Gemini returned an empty response.")

    text = raw_text.strip()

    # Strip outer markdown code fences only if present at boundaries
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    # Try direct parse first
    if text.startswith("{") or text.startswith("["):
        return text

    # Fall back to finding outermost JSON object or array
    obj_start = text.find("{")
    obj_end = text.rfind("}")
    if obj_start != -1 and obj_end > obj_start:
        return text[obj_start : obj_end + 1]

    arr_start = text.find("[")
    arr_end = text.rfind("]")
    if arr_start != -1 and arr_end > arr_start:
        return text[arr_start : arr_end + 1]

    raise GeminiServiceError("No JSON object found in Gemini response.")


def _is_retryable(exc: Exception) -> bool:
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        return code in {429, 500, 502, 503, 504}
    msg = str(exc).lower()
    return any(token in msg for token in ("timeout", "timed out", "temporarily", "rate limit", "429", "503"))


class GeminiService:
    """Stateless wrapper around the official Google GenAI SDK (no shared chat session)."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._client: Optional[genai.Client] = None

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.gemini_api_key.strip())

    def _get_client(self) -> genai.Client:
        if not self.is_configured:
            raise GeminiServiceError(
                "GEMINI_API_KEY is not configured on the backend server."
            )
        if self._client is None:
            timeout_ms = int(max(5.0, self.settings.gemini_timeout_seconds) * 1000)
            self._client = genai.Client(
                api_key=self.settings.gemini_api_key.strip(),
                http_options=genai_types.HttpOptions(timeout=timeout_ms),
            )
        return self._client

    def generate_json(
        self,
        *,
        system_instruction: str,
        prompt: str,
        response_model: Type[T],
        temperature: float = 0.4,
        max_output_tokens: int = 2048,
    ) -> T:
        """Generate structured JSON validated strictly against a Pydantic model."""
        client = self._get_client()
        max_attempts = max(1, self.settings.gemini_max_retries + 1)
        last_error: Optional[Exception] = None

        config = genai_types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            response_mime_type="application/json",
            response_schema=response_model,
        )

        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.generate_content(
                    model=self.settings.gemini_model,
                    contents=prompt,
                    config=config,
                )
                raw_text = getattr(response, "text", None) or ""
                json_text = extract_json_object(raw_text)
                parsed_dict = json.loads(json_text)
                return response_model.model_validate(parsed_dict)
            except (json.JSONDecodeError, ValidationError, GeminiServiceError) as exc:
                last_error = exc
                logger.warning(
                    "Invalid structured output from Gemini (attempt %d/%d): %s",
                    attempt,
                    max_attempts,
                    exc,
                )
                if attempt < max_attempts:
                    # Append explicit schema repair hint on retry
                    prompt = (
                        f"{prompt}\n\nIMPORTANT: Your previous response could not be parsed "
                        f"against the required JSON schema ({exc}). Return ONLY valid JSON."
                    )
                    time.sleep(0.4 * attempt)
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Gemini API call failed (attempt %d/%d): %s",
                    attempt,
                    max_attempts,
                    exc,
                )
                if attempt < max_attempts and _is_retryable(exc):
                    time.sleep(0.8 * (2 ** (attempt - 1)))
                    continue
                break

        raise GeminiServiceError(
            f"Failed to obtain valid structured response from Gemini: {last_error}"
        ) from last_error

    def embed_texts(
        self,
        texts: List[str],
        *,
        task_type: str = "RETRIEVAL_DOCUMENT",
        batch_size: int = 50,
    ) -> List[List[float]]:
        """Generate real dense embeddings using the configured Gemini embedding model."""
        if not texts:
            return []

        client = self._get_client()
        vectors: List[List[float]] = []

        for start in range(0, len(texts), batch_size):
            batch = texts[start : start + batch_size]
            max_attempts = max(1, self.settings.gemini_max_retries + 1)
            last_error: Optional[Exception] = None

            for attempt in range(1, max_attempts + 1):
                try:
                    response = client.models.embed_content(
                        model=self.settings.gemini_embedding_model,
                        contents=batch,
                        config=genai_types.EmbedContentConfig(task_type=task_type),
                    )
                    embeddings = getattr(response, "embeddings", None) or []
                    if len(embeddings) != len(batch):
                        raise GeminiServiceError(
                            f"Embedding count mismatch: expected {len(batch)}, got {len(embeddings)}."
                        )
                    for emb in embeddings:
                        values = list(getattr(emb, "values", []) or [])
                        if not values:
                            raise GeminiServiceError("Gemini returned an empty embedding vector.")
                        vectors.append(values)
                    last_error = None
                    break
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "Gemini embedding batch failed (attempt %d/%d): %s",
                        attempt,
                        max_attempts,
                        exc,
                    )
                    if attempt < max_attempts and _is_retryable(exc):
                        time.sleep(0.8 * (2 ** (attempt - 1)))
                        continue
                    break

            if last_error is not None:
                raise GeminiServiceError(
                    f"Failed to generate embeddings with model '{self.settings.gemini_embedding_model}': {last_error}"
                ) from last_error

        return vectors

    def list_available_embedding_models(self) -> List[str]:
        """Inspect available embedding models from the Gemini API (diagnostic helper)."""
        client = self._get_client()
        names: List[str] = []
        for model in client.models.list():
            name = getattr(model, "name", "")
            actions = getattr(model, "supported_actions", None) or []
            if "embed" in name.lower() or "embedContent" in actions:
                names.append(name)
        return names

    def raw_ping(self) -> Any:
        client = self._get_client()
        return client.models.generate_content(
            model=self.settings.gemini_model,
            contents="Reply with the single word OK.",
        )
