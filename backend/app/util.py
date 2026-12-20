"""Shared small helpers."""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

SECRET_PATTERNS = [
    re.compile(r"fb-free-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s\"']+"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)[^\s\"',;]+"),
]


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return default


def redact(text: str) -> str:
    """Remove credential-like values before text reaches logs or events."""
    out = text
    for pattern in SECRET_PATTERNS:
        if pattern.groups:
            out = pattern.sub(lambda m: m.group(1) + "[REDACTED]", out)
        else:
            out = pattern.sub("[REDACTED]", out)
    return out


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [redact_obj(v) for v in value]
    if isinstance(value, dict):
        return {str(k): redact_obj(v) for k, v in value.items()}
    return value


SAFE_SLUG = re.compile(r"[^a-z0-9_-]+")


def slug(value: str, fallback: str = "item") -> str:
    out = SAFE_SLUG.sub("_", value.strip().lower()).strip("_")
    return out[:48] or fallback
