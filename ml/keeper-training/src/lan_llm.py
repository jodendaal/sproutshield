import asyncio
import json
import os
import re
from typing import Any, Optional
import httpx

# Configure via environment variables for Ollama, LiteLLM, vLLM, or any OpenAI-compatible server
ENDPOINT_77 = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1")
ENDPOINT_132 = os.environ.get("LLM_SECONDARY_BASE_URL", ENDPOINT_77)

MODEL_WARMIND = os.environ.get("LLM_PRIMARY_MODEL", "qwen3:32b")
MODEL_GLM = os.environ.get("LLM_JUDGE_MODEL", MODEL_WARMIND)
MODEL_QWEN4 = os.environ.get("LLM_SECONDARY_MODEL", MODEL_WARMIND)
API_KEY = os.environ.get("LLM_API_KEY", "")


def extract_json_block(text: str) -> Optional[Any]:
    """Robustly parse JSON object or array from an LLM response."""
    if not text:
        return None
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s)
    s = s.strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    for open_c, close_c in [("[", "]"), ("{", "}")]:
        start = s.find(open_c)
        end = s.rfind(close_c)
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(s[start : end + 1])
            except Exception:
                pass
    return None


class AsyncLanLLM:
    def __init__(self, base_url: str, model: str, max_concurrency: int = 16, timeout: float = 90.0):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.sem = asyncio.Semaphore(max_concurrency)
        headers = {"Authorization": f"Bearer {API_KEY}"} if API_KEY else {}
        self.client = httpx.AsyncClient(
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=10.0),
            limits=httpx.Limits(max_connections=max_concurrency + 8, max_keepalive_connections=max_concurrency),
        )

    async def close(self):
        await self.client.aclose()

    async def chat_json(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int = 4096,
        retries: int = 3,
        enable_thinking: bool = False,
    ) -> Optional[Any]:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": enable_thinking},
        }
        for attempt in range(retries):
            async with self.sem:
                try:
                    resp = await self.client.post(f"{self.base_url}/chat/completions", json=payload)
                    resp.raise_for_status()
                    data = resp.json()
                    msg = data["choices"][0]["message"]
                    content = msg.get("content") or ""
                    parsed = extract_json_block(content)
                    if parsed is not None:
                        return parsed
                except Exception:
                    await asyncio.sleep(0.5 * (attempt + 1))
        return None
