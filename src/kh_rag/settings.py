import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DEFAULTS = {
    "llm_url": "http://127.0.0.1:8081/v1/chat/completions",
    "model": "local",
    "max_tokens": 240,
    "timeout_seconds": 52,
    "context_chars": 5400,
    "top_k": 5,
    "min_similarity": 0.79,
    "priority_bonus": 0.20,
    "embedding_threads": 2,
}

def settings():
    path = ROOT / "config/settings.json"
    return DEFAULTS | (json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {})
