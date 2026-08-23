"""OpenAI-compatible LLM client used by the RCA engine.

Works with Ollama, vLLM, LM Studio or any cloud provider exposing the
``/v1/chat/completions`` interface — switching providers is a config change,
never a code change. JSON mode is requested when supported and always
verified on the client side, with one corrective retry that feeds the parse
error back to the model.
"""

from __future__ import annotations

import json
import logging
import re

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when the provider cannot produce a usable response."""


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def strip_code_fences(text: str) -> str:
    return _FENCE_RE.sub("", text.strip())


def parse_json_object(raw: str) -> dict:
    """Parse a JSON object from an LLM reply, tolerating code fences and prose."""
    text = strip_code_fences(raw).strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    # Fall back to the outermost brace block (models sometimes add prose).
    start, end = text.find("{"), text.rfind("}")
    if start >= 0 and end > start:
        data = json.loads(text[start : end + 1])
        if isinstance(data, dict):
            return data
    raise ValueError("reply is not a JSON object")


class LLMClient:
    """Minimal chat client with JSON mode + corrective retry."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_s: int | None = None,
        temperature: float | None = None,
    ) -> None:
        from openai import OpenAI
        from rca_common.config import get_settings

        s = get_settings()
        self.base_url = base_url or s.llm_base_url
        self.model = model or s.llm_model
        self.api_key = api_key or s.llm_api_key
        self.timeout_s = timeout_s or s.llm_timeout_s
        self.temperature = temperature if temperature is not None else s.llm_temperature
        # Reuse a single client instance for connection pooling
        self._client = OpenAI(base_url=self.base_url, api_key=self.api_key, timeout=self.timeout_s)

    def _create(self, messages: list[dict], json_mode: bool):
        client = self._client
        kwargs: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
            try:
                return client.chat.completions.create(**kwargs)
            except Exception as exc:  # noqa: BLE001 — provider without JSON-mode support
                logger.debug("JSON mode rejected (%s); retrying plain", exc)
                kwargs.pop("response_format", None)
        return client.chat.completions.create(**kwargs)

    def chat(self, system: str, user: str, *, json_mode: bool = False) -> str:
        response = self._create(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_mode=json_mode,
        )
        content = response.choices[0].message.content or ""
        usage = getattr(response, "usage", None)
        if usage is not None:
            logger.debug(
                "llm usage: prompt=%s completion=%s",
                getattr(usage, "prompt_tokens", "?"),
                getattr(usage, "completion_tokens", "?"),
            )
        return content

    def chat_json(self, system: str, user: str, retries: int = 1) -> dict:
        """Chat expecting a JSON object; on parse failure retry with feedback."""
        feedback = ""
        last_error = "unknown error"
        for _ in range(retries + 1):
            raw = self.chat(system, user + feedback, json_mode=True)
            try:
                return parse_json_object(raw)
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                logger.warning("LLM reply was not valid JSON: %s", last_error)
                feedback = (
                    "\n\nIMPORTANT: your previous reply was not valid JSON "
                    f"({last_error}). Respond again with a single JSON object "
                    "and absolutely nothing else."
                )
        raise LLMError(
            f"LLM failed to produce valid JSON after {retries + 1} attempts: {last_error}"
        )
