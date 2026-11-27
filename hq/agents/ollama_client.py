import os
import httpx
import logging
from typing import Optional, List

logger = logging.getLogger("OllamaClient")
DEFAULT_OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
PREFERRED_MODELS = [
    os.getenv("OLLAMA_MODEL", "llama3.2:3b"),
    "qwen2.5:3b",
    "qwen2.5:0.5b",
    "llama3.2:1b"
]

class OllamaClient:
    def __init__(self, host: str = DEFAULT_OLLAMA_HOST, timeout: float = 8.0):
        self.host = host.rstrip("/")
        self.timeout = timeout
        self._active_model: Optional[str] = None

    def get_active_model(self) -> str:
        if self._active_model:
            return self._active_model

        # Query Ollama for installed models
        try:
            r = httpx.get(f"{self.host}/api/tags", timeout=3.0)
            if r.status_code == 200:
                data = r.json()
                installed = [m["name"] for m in data.get("models", [])]
                for pref in PREFERRED_MODELS:
                    for inst in installed:
                        if pref in inst:
                            self._active_model = inst
                            logger.info(f"Using detected Ollama model: {self._active_model}")
                            return self._active_model
                if installed:
                    self._active_model = installed[0]
                    return self._active_model
        except Exception as e:
            logger.warning(f"Could not connect to Ollama: {e}")

        self._active_model = PREFERRED_MODELS[0]
        return self._active_model

    def generate(self, prompt: str, system: Optional[str] = None, max_retries: int = 0) -> Optional[str]:
        model = self.get_active_model()
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0.0,
                "num_predict": 128
            }
        }
        if system:
            payload["system"] = system

        for attempt in range(max_retries + 1):
            try:
                r = httpx.post(
                    f"{self.host}/api/generate",
                    json=payload,
                    timeout=self.timeout
                )
                if r.status_code == 200:
                    text = r.json().get("response", "").strip()
                    if text:
                        return text
            except Exception as e:
                logger.warning(f"Ollama inference attempt {attempt + 1} failed: {e}")
                
        return None
