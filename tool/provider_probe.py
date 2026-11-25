#!/usr/bin/env python3
"""OpenAI 兼容 provider 验收探针：默认不发请求，--yes 才执行并输出脱敏报告。"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from pipeline_llm import BAILU_BASE, BAILU_HEADERS  # noqa: E402


def redact(value, secrets):
    if isinstance(value, dict):
        return {key: redact(item, secrets) for key, item in value.items()}
    if isinstance(value, list):
        return [redact(item, secrets) for item in value]
    if not isinstance(value, str):
        return value
    for secret in secrets:
        if secret:
            value = value.replace(secret, "***")
    return re.sub(r"sk-[A-Za-z0-9_-]+", "***", value)


def reasoning_leak(text):
    return bool(re.search(r"</?think>|^The user asks:", text or "", re.IGNORECASE | re.MULTILINE))


def parse_sse_line(line):
    line = line.strip()
    if not line.startswith("data:"):
        return None
    data = line[5:].strip()
    if data == "[DONE]":
        return {"done": True}
    try:
        event = json.loads(data)
    except Exception:
        return None
    choices = event.get("choices") or []
    if not choices:
        return None
    delta = choices[0].get("delta") or {}
    return {
        "done": False,
        "content": delta.get("content") or "",
        "reasoning": delta.get("reasoning_content") or "",
    }


def request_json(base, key, payload, headers, timeout):
    request = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Authorization": "Bearer " + key},
        method="POST",
    )
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read().decode("utf-8", "replace")
    except Exception as exc:
        status = 0
        raw = type(exc).__name__ + ": " + str(exc)
    try:
        body = json.loads(raw)
    except Exception:
        body = {}
    choice = (body.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    return {
        "status": status,
        "ms": int((time.time() - started) * 1000),
        "finish": choice.get("finish_reason"),
        "content": message.get("content") or "",
        "reasoning": message.get("reasoning_content") or "",
        "usage": body.get("usage"),
        "error": raw[:400] if status != 200 else "",
    }


def request_stream(base, key, payload, headers, timeout):
    request = urllib.request.Request(
        base.rstrip("/") + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={**headers, "Authorization": "Bearer " + key},
        method="POST",
    )
    started = time.time()
    first_content_ms = None
    chunks = 0
    content = []
    reasoning_chars = 0
    status = 0
    error = ""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            for raw_line in response:
                event = parse_sse_line(raw_line.decode("utf-8", "replace"))
                if not event:
                    continue
                if event["done"]:
                    break
                if event["content"] or event["reasoning"]:
                    chunks += 1
                if event["content"]:
                    if first_content_ms is None:
                        first_content_ms = int((time.time() - started) * 1000)
                    content.append(event["content"])
                reasoning_chars += len(event["reasoning"])
    except urllib.error.HTTPError as exc:
        status = exc.code
        error = exc.read().decode("utf-8", "replace")[:400]
    except Exception as exc:
        status = 0
        error = type(exc).__name__ + ": " + str(exc)
    return {
        "status": status,
        "ms": int((time.time() - started) * 1000),
        "first_content_ms": first_content_ms,
        "chunks": chunks,
        "content": "".join(content),
        "reasoning_chars": reasoning_chars,
        "error": error,
    }


def scene_prompt():
    from generate_novel import scene_prompt as build_scene_prompt

    prompt = build_scene_prompt(
        1,
        4,
        "起",
        "新信息=邵听寒被当众夺走灵佩；变化=他接下封印任务；主角选择=他当众反问师兄；钩子=封印传出与他相同的声音。",
        ["执事宣布夺走灵佩", "师兄露出马脚", "邵听寒当众反问", "封印传出呼救"],
        "上一章他刚拿到残缺丹方。",
        "玄幻",
        state="邵听寒：男性，太微道庭外门弟子，灵脉被废。",
        protagonist="邵听寒",
        world="太微道庭以灵脉径验区分弟子。",
        is_opening=True,
        world_terms=("太微道庭", "灵脉", "丹方"),
    )
    return prompt + chr(10) + "本场景约 1000~1400 汉字，只输出正文。"


def writing_metrics(text):
    from fanqie_review import review_chapter
    from fanqie_text import count_words
    from gen_quality import (
        deep_ai_metrics,
        has_ending_hook,
        side_reaction_per_thousand,
        thrill_per_thousand,
    )

    review = review_chapter(
        text,
        idx=1,
        genre="玄幻",
        protagonist="邵听寒",
        world_terms=("太微道庭", "灵脉", "丹方"),
        has_hook=has_ending_hook(text),
    )
    return {
        "chars": len(text),
        "words": count_words(text),
        "hook": has_ending_hook(text),
        "thrill_per_k": thrill_per_thousand(text, "玄幻"),
        "side_reaction_per_k": side_reaction_per_thousand(text),
        "ai_level": deep_ai_metrics(text).get("level"),
        "pronoun_he": text.count("他"),
        "pronoun_she": text.count("她"),
        "world_hits": [term for term in ("太微道庭", "灵脉", "丹方") if term in text],
        "review_score_scene_only": review.get("score"),
        "review_problem_types": [problem["type"] for problem in review.get("problems", [])],
    }


def probe_key(label, key, args, headers, secrets):
    base = args.base_url.rstrip("/")
    report = {"key_env": label}
    failures = []
    warnings = []

    models_request = urllib.request.Request(
        base + "/models",
        headers={**headers, "Authorization": "Bearer " + key},
        method="GET",
    )
    try:
        with urllib.request.urlopen(models_request, timeout=args.timeout) as response:
            models_body = json.loads(response.read().decode("utf-8", "replace"))
        report["models"] = {
            "status": 200,
            "count": len(models_body.get("data", [])),
            "target_listed": any(
                item.get("id") == args.model
                for item in models_body.get("data", [])
                if isinstance(item, dict)
            ),
        }
    except Exception as exc:
        report["models"] = {"status": getattr(exc, "code", 0), "error": str(exc)}
        warnings.append("models_endpoint")

    chat = request_json(
        base,
        key,
        {
            "model": args.model,
            "messages": [{"role": "user", "content": "Reply only OK"}],
            "temperature": 0,
            "max_tokens": 512,
            "stream": False,
        },
        headers,
        args.timeout,
    )
    report["chat"] = {
        key: value for key, value in chat.items()
        if key not in {"content", "reasoning"}
    }
    report["chat"]["content_preview"] = chat["content"][:80]
    report["chat"]["reasoning_chars"] = len(chat["reasoning"])
    report["chat"]["reasoning_leak"] = reasoning_leak(chat["content"])
    if chat["status"] != 200 or not chat["content"].strip() or report["chat"]["reasoning_leak"]:
        failures.append("chat")

    stream = request_stream(
        base,
        key,
        {
            "model": args.model,
            "messages": [{"role": "user", "content": "Write one short Chinese suspense sentence."}],
            "temperature": 0.6,
            "max_tokens": 512,
            "stream": True,
        },
        headers,
        args.timeout,
    )
    report["stream"] = {key: value for key, value in stream.items() if key != "content"}
    report["stream"]["content_preview"] = stream["content"][:120]
    report["stream"]["reasoning_leak"] = reasoning_leak(stream["content"])
    if stream["status"] != 200 or not stream["content"].strip() or report["stream"]["reasoning_leak"]:
        failures.append("stream")

    structured = request_json(
        base,
        key,
        {
            "model": args.model,
            "messages": [{
                "role": "user",
                "content": "Return exactly one JSON object with keys ok and items; ok is true and items is an empty array.",
            }],
            "temperature": 0.2,
            "max_tokens": 4000,
            "stream": False,
        },
        headers,
        args.timeout,
    )
    try:
        parsed = json.loads(structured["content"])
        structured_ok = isinstance(parsed, dict) and parsed.get("ok") is True
    except Exception:
        parsed = None
        structured_ok = False
    report["structured"] = {
        "status": structured["status"],
        "ms": structured["ms"],
        "finish": structured["finish"],
        "parsed": structured_ok,
        "reasoning_chars": len(structured["reasoning"]),
        "usage": structured["usage"],
        "preview": structured["content"][:160],
        "error": structured["error"],
    }
    if structured["status"] != 200 or not structured_ok:
        failures.append("structured")

    if args.writing:
        from generate_novel import SYSTEM_PROMPT

        prompt = scene_prompt()
        writing = request_json(
            base,
            key,
            {
                "model": args.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.8,
                "max_tokens": args.writing_tokens,
                "stream": False,
            },
            headers,
            args.timeout,
        )
        report["writing"] = {
            "status": writing["status"],
            "ms": writing["ms"],
            "finish": writing["finish"],
            "reasoning_chars": len(writing["reasoning"]),
            "usage": writing["usage"],
            "error": writing["error"],
        }
        if writing["content"].strip():
            report["writing"].update(writing_metrics(writing["content"]))
            report["writing"]["head"] = writing["content"][:120]
            report["writing"]["tail"] = writing["content"][-120:]
            report["writing"]["reasoning_leak"] = reasoning_leak(writing["content"])
            if report["writing"]["reasoning_leak"]:
                failures.append("writing_reasoning_leak")
        else:
            report["writing"]["reasoning_leak"] = False
            failures.append("writing")
        if args.check_low_budget:
            low = request_json(
                base,
                key,
                {
                    "model": args.model,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.8,
                    "max_tokens": 1500,
                    "stream": False,
                },
                headers,
                args.timeout,
            )
            report["low_budget"] = {
                "status": low["status"],
                "ms": low["ms"],
                "finish": low["finish"],
                "content_chars": len(low["content"]),
                "reasoning_chars": len(low["reasoning"]),
                "usage": low["usage"],
                "error": low["error"],
            }
            if not low["content"].strip():
                warnings.append("low_budget_empty")

    report["failures"] = failures
    report["warnings"] = warnings
    return redact(report, secrets)


def build_parser():
    parser = argparse.ArgumentParser(description="OpenAI 兼容 provider 验收探针（默认 dry-run）")
    parser.add_argument("--base-url", default=BAILU_BASE)
    parser.add_argument("--model", default="bailu-2.8")
    parser.add_argument("--key-env", action="append", help="Key 所在环境变量名，可重复")
    parser.add_argument("--yes", action="store_true", help="确认发送真实请求")
    parser.add_argument("--writing", action="store_true", help="追加真实小说场景写作测试")
    parser.add_argument("--check-low-budget", action="store_true", help="追加 1500 token 预算对照")
    parser.add_argument("--writing-tokens", type=int, default=12000)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--output", type=Path)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.check_low_budget and not args.writing:
        parser.error("--check-low-budget 需要同时指定 --writing")
    key_envs = args.key_env or ["NOVEL_KEY_BAILU_K1", "NOVEL_KEY_BAILU_K2"]
    keys = [(name, os.environ.get(name, "")) for name in key_envs]
    missing = [name for name, value in keys if not value]
    if missing:
        print("missing key env: " + ", ".join(missing), file=sys.stderr)
        return 2
    if not args.yes:
        print("DRY-RUN: no requests will be sent")
        print("base_url=" + args.base_url)
        print("model=" + args.model)
        print("key_envs=" + ",".join(key_envs))
        print("planned=chat,stream,structured" + (",writing,low_budget" if args.writing else ""))
        return 0

    secrets = [value for _, value in keys]
    headers = {"Content-Type": "application/json", "Accept": "application/json", **BAILU_HEADERS}
    report = {"base_url": args.base_url, "model": args.model, "keys": {}}
    for label, key in keys:
        report["keys"][label] = probe_key(label, key, args, headers, secrets)
        print(label, json.dumps(report["keys"][label], ensure_ascii=False))
    failed = [
        label
        for label, item in report["keys"].items()
        if item.get("failures")
    ]
    report["failed_key_labels"] = failed
    output = args.output or (ROOT / "verify-logs" / ("provider_probe_%s.json" % re.sub(r"[^A-Za-z0-9_.-]", "_", args.model)))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(redact(report, secrets), ensure_ascii=False, indent=2), encoding="utf-8")
    print("REPORT " + str(output))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
