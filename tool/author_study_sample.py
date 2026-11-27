#!/usr/bin/env python3
"""按固定提示词批量采样两个模型，并记录脱敏的调用与失败账本。"""
import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from author_study_collect import append_api_call
from author_study_common import (
    ROOT,
    SCHEMA_VERSION,
    append_jsonl,
    count_words,
    load_jsonl,
    new_id,
    normalize_usage,
    redact,
    require_id,
    text_sha256,
    utc_now,
    validate_base_url,
    write_text_atomic,
)

PROFILES = {
    "intern-flash": {
        "base_url": "https://discovery-api.intern-ai.org.cn/v1",
        "model": "deepseek-v4.1-flash-1017",
        "key_envs": ("INKSMITH_INTERN_KEY_1", "INKSMITH_INTERN_KEY_2"),
    },
    "bailu": {
        "base_url": "https://bailucode.com/openapi/v1",
        "model": "bailu-2.8",
        "key_envs": ("INKSMITH_BAILU_KEY_1", "INKSMITH_BAILU_KEY_2"),
        "headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
            ),
        },
    },
}
RETRY_STATUSES = {0, 401, 403, 404, 408, 409, 425, 429, 500, 502, 503, 504}


def reasoning_leak(text):
    import re

    return bool(re.search(r"</?think>|^The user asks:", text or "", re.IGNORECASE | re.MULTILINE))


def request_chat(base_url, key, payload, timeout, stream, headers=None):
    request = urllib.request.Request(
        base_url + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "Accept": "application/json",
            **(headers or {}),
        },
        method="POST",
    )
    started = time.monotonic()
    first_content_ms = None
    content = []
    reasoning = []
    usage = None
    finish = None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            if not stream:
                raw = response.read().decode("utf-8", "replace")
                body = json.loads(raw)
                choice = (body.get("choices") or [{}])[0]
                message = choice.get("message") or {}
                content = [message.get("content") or ""]
                reasoning = [message.get("reasoning_content") or ""]
                usage = body.get("usage")
                finish = choice.get("finish_reason")
            else:
                for raw_line in response:
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if event.get("usage"):
                        usage = event["usage"]
                    choices = event.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0]
                    delta = choice.get("delta") or {}
                    piece = delta.get("content") or ""
                    if piece and first_content_ms is None:
                        first_content_ms = int((time.monotonic() - started) * 1000)
                    content.append(piece)
                    reasoning.append(delta.get("reasoning_content") or "")
                    finish = choice.get("finish_reason") or finish
    except urllib.error.HTTPError as exc:
        status = exc.code
        error = exc.read(2000).decode("utf-8", "replace")
    except Exception as exc:
        status = 0
        error = type(exc).__name__ + ": " + str(exc)
    else:
        error = ""
    text = "".join(content)
    return {
        "http_status": status,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "first_content_ms": first_content_ms,
        "content": text,
        "reasoning_chars": len("".join(reasoning)),
        "usage": normalize_usage(usage),
        "finish": finish,
        "error": error[:1000],
    }


def failure_reason(result):
    if result["http_status"] != 200:
        return "http_error"
    if not result["content"].strip():
        return "empty_content_with_reasoning" if result["reasoning_chars"] else "empty_content"
    if reasoning_leak(result["content"]):
        return "reasoning_leak"
    if result["finish"] == "length":
        return "truncated"
    if result["finish"] == "content_filter":
        return "content_filter"
    return ""


def is_retryable(result):
    if result["http_status"] not in RETRY_STATUSES:
        return False
    return '"retryable":false' not in result.get("error", "").replace(" ", "")


def call_with_failover(profile_name, profile, keys, messages, args, root):
    logical_request_id = new_id()
    attempts = []
    secrets = [value for _, value in keys]
    payload = {
        "model": profile["model"],
        "messages": messages,
        "temperature": args.temperature,
        "max_tokens": args.max_tokens,
        "stream": args.stream,
    }
    prompt_hash = text_sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    last = None
    attempt_number = 0
    succeeded = False
    for key_alias, key in keys:
        for key_attempt in range(1, args.max_retries_per_key + 2):
            attempt_number += 1
            result = request_chat(profile["base_url"], key, payload, args.timeout, args.stream, profile.get("headers"))
            reason = failure_reason(result)
            attempt = {
                "schema_version": SCHEMA_VERSION,
                "recorded_at": utc_now(),
                "study_id": args.study_id,
                "run_id": args.run_id,
                "logical_request_id": logical_request_id,
                "attempt": attempt_number,
                "key_attempt": key_attempt,
                "profile": profile_name,
                "model": profile["model"],
                "base_url": profile["base_url"],
                "key_env": key_alias,
                "prompt_sha256": prompt_hash,
                "status": "ok" if not reason else "failed",
                "http_status": result["http_status"],
                "elapsed_ms": result["elapsed_ms"],
                "first_content_ms": result["first_content_ms"],
                "content_chars": len(result["content"]),
                "reasoning_chars": result["reasoning_chars"],
                "usage": result["usage"],
                "finish": result["finish"],
                "failure_reason": reason,
                "error": result["error"],
            }
            append_api_call(root, attempt, secrets)
            attempts.append(attempt)
            last = result
            if not reason:
                succeeded = True
                break
            if not is_retryable(result) or key_attempt > args.max_retries_per_key:
                break
            delay = args.retry_base_seconds * (2 ** (key_attempt - 1))
            time.sleep(delay + random.uniform(0, args.retry_base_seconds * 0.2))
        if succeeded:
            break
    return {
        "logical_request_id": logical_request_id,
        "prompt_sha256": prompt_hash,
        "attempts": attempts,
        "result": last,
        "failure_reason": failure_reason(last),
    }


def load_prompts(path):
    prompts = []
    seen = set()
    for row in load_jsonl(path):
        prompt_id = require_id(row.get("id"), "prompt id")
        if prompt_id in seen:
            raise ValueError(f"提示词 id 重复: {prompt_id}")
        seen.add(prompt_id)
        if "messages" in row:
            messages = row["messages"]
        else:
            messages = []
            if row.get("system"):
                messages.append({"role": "system", "content": row["system"]})
            messages.append({"role": "user", "content": row.get("user", "")})
        if not isinstance(messages, list) or not messages:
            raise ValueError(f"提示词 {prompt_id} 的 messages 必须是非空数组")
        for message in messages:
            if not isinstance(message, dict) or message.get("role") not in {"system", "user", "assistant"}:
                raise ValueError(f"提示词 {prompt_id} 含非法消息")
            if not isinstance(message.get("content"), str) or not message["content"].strip():
                raise ValueError(f"提示词 {prompt_id} 含空消息")
        if not any(message["role"] == "user" for message in messages):
            raise ValueError(f"提示词 {prompt_id} 缺少 user 消息")
        prompts.append({"id": prompt_id, "messages": messages})
    if not prompts:
        raise ValueError("提示词文件为空")
    return prompts


def selected_profiles(name):
    return list(PROFILES) if name == "all" else [name]


def resolve_keys(profile, require):
    keys = [(alias, os.environ.get(alias, "")) for alias in profile["key_envs"]]
    keys = [(alias, value) for alias, value in keys if value]
    if require and not keys:
        raise ValueError("没有可用 Key 环境变量: " + ", ".join(profile["key_envs"]))
    return keys


def run(args):
    root = Path(args.out_dir) / args.study_id
    prompts = load_prompts(args.prompts_file)
    if args.prompt_id:
        prompts = [prompt for prompt in prompts if prompt["id"] == args.prompt_id]
        if not prompts:
            raise ValueError(f"提示词文件中没有 id={args.prompt_id}")
    profiles = selected_profiles(args.profile)
    for name in profiles:
        validate_base_url(PROFILES[name]["base_url"])
    keys_by_profile = {name: resolve_keys(PROFILES[name], args.yes) for name in profiles}
    if not args.yes:
        print(json.dumps({
            "dry_run": True,
            "study_id": args.study_id,
            "run_id": args.run_id,
            "profiles": [{
                "name": name,
                "base_url": PROFILES[name]["base_url"],
                "model": PROFILES[name]["model"],
                "key_envs": list(PROFILES[name]["key_envs"]),
                "available_key_count": len(keys_by_profile[name]),
            } for name in profiles],
            "prompt_count": len(prompts),
            "repeat": args.repeat,
            "planned_requests": len(prompts) * args.repeat * len(profiles),
            "stream": args.stream,
            "max_tokens": args.max_tokens,
            "temperature": args.temperature,
            "max_retries_per_key": args.max_retries_per_key,
            "retry_base_seconds": args.retry_base_seconds,
        }, ensure_ascii=False, indent=2))
        return 0
    existing_rows = load_jsonl(root / "samples.jsonl")
    existing = {row.get("sample_id"): row for row in existing_rows}
    planned_ids = [
        f"{args.run_id}--{name}--{prompt['id']}--r{repeat:02d}"
        for name in profiles
        for prompt in prompts
        for repeat in range(1, args.repeat + 1)
    ]
    if not args.resume:
        conflicts = [sample_id for sample_id in planned_ids if sample_id in existing]
        if conflicts:
            raise ValueError("样本已存在，未发送请求；使用 --resume 或新的 run-id: " + ", ".join(conflicts[:5]))
    failed = 0
    skipped = 0
    for profile_name in profiles:
        profile = PROFILES[profile_name]
        keys = keys_by_profile[profile_name]
        secrets = [value for _, value in keys]
        for prompt in prompts:
            for repeat in range(1, args.repeat + 1):
                sample_id = f"{args.run_id}--{profile_name}--{prompt['id']}--r{repeat:02d}"
                prior = existing.get(sample_id, {})
                if args.resume and prior.get("status") == "ok" and prior.get("text_file") and (root / prior["text_file"]).is_file():
                    skipped += 1
                    continue
                outcome = call_with_failover(profile_name, profile, keys, prompt["messages"], args, root)
                result = outcome["result"]
                status = "ok" if not outcome["failure_reason"] else "failed"
                relative_text = f"samples/{sample_id}.txt"
                if result["content"]:
                    write_text_atomic(root / relative_text, result["content"])
                record = {
                    "schema_version": SCHEMA_VERSION,
                    "sample_id": sample_id,
                    "run_id": args.run_id,
                    "created_at": utc_now(),
                    "study_id": args.study_id,
                    "profile": profile_name,
                    "model": profile["model"],
                    "prompt_id": prompt["id"],
                    "repeat": repeat,
                    "messages": prompt["messages"],
                    "prompt_sha256": outcome["prompt_sha256"],
                    "parameters": {"temperature": args.temperature, "max_tokens": args.max_tokens, "stream": args.stream},
                    "status": status,
                    "failure_reason": outcome["failure_reason"],
                    "content": result["content"],
                    "text_file": relative_text if result["content"] else None,
                    "words": count_words(result["content"]),
                    "usage": result["usage"],
                    "elapsed_ms": sum(item["elapsed_ms"] for item in outcome["attempts"]),
                    "first_content_ms": result["first_content_ms"],
                    "attempt_count": len(outcome["attempts"]),
                    "key_envs": [item["key_env"] for item in outcome["attempts"]],
                    "logical_request_id": outcome["logical_request_id"],
                }
                append_jsonl(root / "samples.jsonl", record, secrets)
                if status == "ok":
                    print(f"OK {sample_id} words={record['words']} attempts={record['attempt_count']}")
                else:
                    failed += 1
                    print(f"FAIL {sample_id} reason={outcome['failure_reason']} attempts={record['attempt_count']}")
    print(json.dumps({"ok": failed == 0, "failed": failed, "skipped": skipped, "root": str(root)}, ensure_ascii=False))
    return 1 if failed else 0


def build_parser():
    parser = argparse.ArgumentParser(description="作者研究模型同题采样与调用账本")
    parser.add_argument("--study-id", required=True)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--profile", choices=["all", *PROFILES], default="all")
    parser.add_argument("--prompts-file", type=Path, required=True)
    parser.add_argument("--prompt-id")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--temperature", type=float, default=0.8)
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--max-retries-per-key", type=int, default=1)
    parser.add_argument("--retry-base-seconds", type=float, default=1.5)
    parser.add_argument("--stream", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "author-study")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1 or args.max_tokens < 1 or args.timeout < 1 or not 0 <= args.temperature <= 2:
        parser.error("repeat/max-tokens/timeout 必须大于 0，temperature 必须在 0～2")
    if args.max_retries_per_key < 0 or args.max_retries_per_key > 5 or args.retry_base_seconds <= 0:
        parser.error("max-retries-per-key 必须在 0～5，retry-base-seconds 必须大于 0")
    args.run_id = args.run_id or utc_now().replace(":", "").replace("-", "").replace(".", "")
    try:
        require_id(args.study_id, "study_id")
        require_id(args.run_id, "run_id")
        return run(args)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {redact(str(exc))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
