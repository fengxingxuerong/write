#!/usr/bin/env python3
"""作者研究采集共用逻辑：脱敏、原子写入、JSONL 与 token 口径。"""
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

if os.name == "nt":
    import msvcrt
else:
    import fcntl

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from fanqie_text import count_words as count_words  # noqa: E402

SCHEMA_VERSION = 1
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]+")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def new_id():
    return uuid.uuid4().hex


def require_id(value, field):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError(f"{field} 只能包含字母、数字、下划线和连字符，长度 1～80")
    return value


def redact(value, secrets=()):
    if isinstance(value, dict):
        return {key: redact(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    if not isinstance(value, str):
        return value
    for secret in secrets:
        if secret:
            value = value.replace(secret, "***")
    value = KEY_PATTERN.sub("***", value)
    value = re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;\"']+", r"\1***", value)
    return re.sub(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]+=*", "Bearer ***", value)


def validate_base_url(value):
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("base_url 必须是完整的 HTTP(S) 地址")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("base_url 不得包含账号、密码、查询参数或片段")
    return value.rstrip("/")


def normalize_usage(usage):
    usage = usage if isinstance(usage, dict) else {}
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens", usage.get("prompt_eval_count")))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens", usage.get("eval_count")))
    total_tokens = usage.get("total_tokens")
    if total_tokens is None and input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens

    def integer_or_none(value):
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None

    return {
        "known": any(isinstance(value, int) and not isinstance(value, bool) for value in (input_tokens, output_tokens, total_tokens)),
        "input_tokens": integer_or_none(input_tokens),
        "output_tokens": integer_or_none(output_tokens),
        "total_tokens": integer_or_none(total_tokens),
    }


def text_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@contextmanager
def file_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def append_jsonl(path, record, secrets=()):
    path = Path(path)
    line = json.dumps(redact(record, secrets), ensure_ascii=False, separators=(",", ":")) + "\n"
    with file_lock(Path(str(path) + ".lock")):
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
            handle.flush()
            os.fsync(handle.fileno())


def write_text_atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def write_json_atomic(path, value, secrets=()):
    write_text_atomic(path, json.dumps(redact(value, secrets), ensure_ascii=False, indent=2) + "\n")


def write_jsonl_atomic(path, records, secrets=()):
    text = "".join(json.dumps(redact(row, secrets), ensure_ascii=False, separators=(",", ":")) + "\n" for row in records)
    write_text_atomic(path, text)


def load_jsonl(path):
    records = []
    path = Path(path)
    if not path.exists():
        return records
    with path.open(encoding="utf-8") as handle:
        for line_number, raw in enumerate(handle, 1):
            if not raw.strip():
                continue
            try:
                value = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number} 不是合法 JSON") from exc
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{line_number} 必须是 JSON 对象")
            records.append(value)
    return records
