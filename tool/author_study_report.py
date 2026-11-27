#!/usr/bin/env python3
"""汇总作者研究模型采样结果，输出验收指标与 PASS/FAIL。"""
import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

from author_study_common import (
    ROOT,
    SCHEMA_VERSION,
    count_words,
    load_jsonl,
    normalize_usage,
    redact,
    require_id,
    text_sha256,
    utc_now,
    write_json_atomic,
    write_text_atomic,
)


def percentile(values, quantile):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def average(values):
    return round(sum(values) / len(values), 2) if values else None


def prompt_hash(messages):
    return text_sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def sample_content(root, row):
    content = row.get("content")
    if isinstance(content, str):
        return content
    relative = row.get("text_file")
    if relative:
        path = root / relative
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return ""


def analyze_profile(root, profile, rows, calls, args, all_rows):
    ok_rows = [row for row in rows if row.get("status") == "ok"]
    failed_rows = [row for row in rows if row.get("status") != "ok"]
    logical_ids = {
        row.get("logical_request_id")
        for row in all_rows
        if row.get("profile") == profile and row.get("logical_request_id")
    }
    profile_calls = [row for row in calls if row.get("logical_request_id") in logical_ids]
    attempts_by_request = Counter(row.get("logical_request_id") for row in profile_calls)
    failover_attempts = sum(max(0, count - 1) for count in attempts_by_request.values())
    latency = [row["elapsed_ms"] for row in ok_rows if isinstance(row.get("elapsed_ms"), (int, float))]
    first_content = [row["first_content_ms"] for row in ok_rows if isinstance(row.get("first_content_ms"), (int, float))]
    word_counts = []
    duplicate_hashes = Counter()
    hash_samples = defaultdict(list)
    missing_files = []
    word_mismatches = []
    prompt_mismatches = []
    for row in rows:
        messages = row.get("messages")
        if not isinstance(messages, list) or row.get("prompt_sha256") != prompt_hash(messages):
            prompt_mismatches.append(row.get("sample_id", "?"))
    empty_ok = []
    out_of_range = []
    usage_rows = [normalize_usage(row.get("usage")) for row in profile_calls]
    for row in ok_rows:
        sample_id = row.get("sample_id", "?")
        content = sample_content(root, row)
        words = count_words(content)
        word_counts.append(words)
        if not content.strip():
            empty_ok.append(sample_id)
        if words < args.min_words or words > args.max_words:
            out_of_range.append(sample_id)
        if isinstance(row.get("words"), int) and row["words"] != words:
            word_mismatches.append(sample_id)
        relative = row.get("text_file")
        if not relative or not (root / relative).is_file():
            missing_files.append(sample_id)
        normalized = "".join(content.split())
        if normalized:
            digest = text_sha256(normalized)
            duplicate_hashes[digest] += 1
            hash_samples[digest].append(sample_id)
    duplicate_groups = [
        {"count": count, "sample_ids": hash_samples[digest]}
        for digest, count in duplicate_hashes.items()
        if count > 1
    ]
    duplicate_extras = sum(group["count"] - 1 for group in duplicate_groups)
    failure_rate = len(failed_rows) / len(rows) if rows else 1.0
    out_of_range_rate = len(out_of_range) / len(ok_rows) if ok_rows else None
    duplicate_rate = duplicate_extras / len(ok_rows) if ok_rows else None
    p95_latency = percentile(latency, 0.95)
    gates = [
        {"name": "min_samples", "passed": len(rows) >= args.min_samples, "actual": len(rows), "threshold": args.min_samples},
        {"name": "failure_rate", "passed": failure_rate <= args.max_failure_rate, "actual": round(failure_rate, 4), "threshold": args.max_failure_rate},
        {"name": "empty_ok", "passed": not empty_ok, "actual": len(empty_ok), "threshold": 0},
        {"name": "missing_text_files", "passed": not missing_files, "actual": len(missing_files), "threshold": 0},
        {"name": "word_count_mismatches", "passed": not word_mismatches, "actual": len(word_mismatches), "threshold": 0},
        {"name": "prompt_hash_mismatches", "passed": not prompt_mismatches, "actual": len(prompt_mismatches), "threshold": 0},
        {"name": "out_of_range_rate", "passed": out_of_range_rate is None or out_of_range_rate <= args.max_out_of_range_rate, "actual": None if out_of_range_rate is None else round(out_of_range_rate, 4), "threshold": args.max_out_of_range_rate},
        {"name": "duplicate_rate", "passed": duplicate_rate is None or duplicate_rate <= args.max_duplicate_rate, "actual": None if duplicate_rate is None else round(duplicate_rate, 4), "threshold": args.max_duplicate_rate},
    ]
    if args.max_p95_ms is not None:
        gates.append({
            "name": "p95_latency_ms",
            "passed": p95_latency is not None and p95_latency <= args.max_p95_ms,
            "actual": p95_latency,
            "threshold": args.max_p95_ms,
        })
    reasoning_chars = sum(row.get("reasoning_chars", 0) or 0 for row in profile_calls)
    content_chars = sum(row.get("content_chars", 0) or 0 for row in profile_calls)
    reasoning_ratio = reasoning_chars / (reasoning_chars + content_chars) if reasoning_chars + content_chars else None
    total_tokens = sum(row["total_tokens"] or 0 for row in usage_rows)
    total_words = sum(word_counts)
    known_tokens_per_1k_words = round(total_tokens * 1000 / total_words, 2) if total_tokens and total_words else None
    return {
        "profile": profile,
        "status": "PASS" if all(gate["passed"] for gate in gates) else "FAIL",
        "samples": len(rows),
        "ok_samples": len(ok_rows),
        "failed_samples": len(failed_rows),
        "failure_rate": round(failure_rate, 4),
        "attempts": len(profile_calls),
        "failover_attempts": failover_attempts,
        "latency_ms": {"p50": percentile(latency, 0.50), "p95": p95_latency, "avg": average(latency)},
        "first_content_ms": {"p50": percentile(first_content, 0.50), "p95": percentile(first_content, 0.95)},
        "words": {"min": min(word_counts) if word_counts else None, "max": max(word_counts) if word_counts else None, "avg": average(word_counts)},
        "usage": {
            "known_attempts": sum(row["known"] for row in usage_rows),
            "unknown_attempts": sum(not row["known"] for row in usage_rows),
            "input_tokens": sum(row["input_tokens"] or 0 for row in usage_rows),
            "output_tokens": sum(row["output_tokens"] or 0 for row in usage_rows),
            "total_tokens": total_tokens,
            "known_tokens_per_1k_words": known_tokens_per_1k_words,
        },
        "reasoning_chars": reasoning_chars,
        "content_chars": content_chars,
        "reasoning_char_ratio": None if reasoning_ratio is None else round(reasoning_ratio, 4),
        "failure_reasons": dict(sorted(Counter(row.get("failure_reason", "unknown") for row in failed_rows).items())),
        "duplicate_groups": duplicate_groups,
        "duplicate_rate": None if duplicate_rate is None else round(duplicate_rate, 4),
        "out_of_range_sample_ids": out_of_range,
        "out_of_range_rate": None if out_of_range_rate is None else round(out_of_range_rate, 4),
        "empty_ok_sample_ids": empty_ok,
        "missing_text_file_ids": missing_files,
        "word_count_mismatch_ids": word_mismatches,
        "prompt_hash_mismatch_ids": prompt_mismatches,
        "gates": gates,
    }


def analyze(root, args):
    rows = load_jsonl(root / "samples.jsonl")
    if args.run_id:
        rows = [row for row in rows if row.get("run_id") == args.run_id]
    all_rows = rows
    latest_samples = {}
    for row in rows:
        latest_samples[row.get("sample_id", "?")] = row
    rows = list(latest_samples.values())
    if not rows:
        raise ValueError(f"没有样本: {root / 'samples.jsonl'}" + (f"（run_id={args.run_id}）" if args.run_id else ""))
    calls = load_jsonl(root / "api_calls.jsonl")
    if args.run_id:
        calls = [row for row in calls if row.get("run_id") == args.run_id]
    grouped = defaultdict(list)
    for row in rows:
        grouped[row.get("profile", "unknown")].append(row)
    profiles = [analyze_profile(root, name, grouped[name], calls, args, all_rows) for name in sorted(grouped)]
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now(),
        "study_id": args.study_id,
        "run_id": args.run_id,
        "root": str(root),
        "status": "PASS" if all(item["status"] == "PASS" for item in profiles) else "FAIL",
        "profiles": profiles,
    }


def render_markdown(report):
    def rate(value):
        return "N/A" if value is None else f"{value:.1%}"

    def number(value):
        return "N/A" if value is None else value

    lines = [
        "# 作者研究采样验收报告",
        "",
        f"- 总体：**{report['status']}**",
        f"- 生成时间：{report['generated_at']}",
        "",
        "| 模型 | 结果 | 样本 | 成功 | 失败率 | 切换 Key | P50 耗时 | P95 耗时 | 总 token | 未知用量 | 已知token/千字 | 思考字符占比 | 重复率 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in report["profiles"]:
        lines.append(
            f"| {item['profile']} | {item['status']} | {item['samples']} | {item['ok_samples']} | "
            f"{item['failure_rate']:.1%} | {item['failover_attempts']} | {item['latency_ms']['p50']} ms | "
            f"{item['latency_ms']['p95']} ms | {item['usage']['total_tokens']} | {item['usage']['unknown_attempts']} | "
            f"{number(item['usage']['known_tokens_per_1k_words'])} | {rate(item['reasoning_char_ratio'])} | "
            f"{rate(item['duplicate_rate'])} |"
        )
    for item in report["profiles"]:
        lines.extend(["", f"## {item['profile']}", ""])
        for gate in item["gates"]:
            if not gate["passed"]:
                lines.append(f"- FAIL `{gate['name']}`：实际 {gate['actual']}，阈值 {gate['threshold']}")
        if item["failure_reasons"]:
            lines.append(f"- 失败原因：`{json.dumps(item['failure_reasons'], ensure_ascii=False)}`")
        if item["duplicate_groups"]:
            lines.append(f"- 完全重复稿：{len(item['duplicate_groups'])} 组")
        if item["usage"]["unknown_attempts"]:
            lines.append(f"- {item['usage']['unknown_attempts']} 次调用未返回 usage；token 总数只统计已知部分，不能当总成本。")
    return "\n".join(lines) + "\n"


def build_parser():
    parser = argparse.ArgumentParser(description="作者研究模型采样验收报告")
    parser.add_argument("--study-id", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "author-study")
    parser.add_argument("--min-samples", type=int, default=6)
    parser.add_argument("--max-failure-rate", type=float, default=0.10)
    parser.add_argument("--min-words", type=int, default=1200)
    parser.add_argument("--max-words", type=int, default=4000)
    parser.add_argument("--max-out-of-range-rate", type=float, default=0.20)
    parser.add_argument("--max-duplicate-rate", type=float, default=0.20)
    parser.add_argument("--max-p95-ms", type=int)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-markdown", type=Path)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.min_samples < 1 or args.min_words < 1 or args.max_words < args.min_words:
        parser.error("样本数/字数范围不合法")
    if not all(0 <= value <= 1 for value in (args.max_failure_rate, args.max_out_of_range_rate, args.max_duplicate_rate)):
        parser.error("比例阈值必须在 0～1")
    try:
        require_id(args.study_id, "study_id")
        root = Path(args.out_dir) / args.study_id
        report = analyze(root, args)
        cleaned = redact(report)
        markdown = render_markdown(cleaned)
        if args.output_json:
            write_json_atomic(args.output_json, cleaned)
        if args.output_markdown:
            write_text_atomic(args.output_markdown, markdown)
        if not args.output_json and not args.output_markdown:
            print(markdown)
        else:
            print(json.dumps({"status": cleaned["status"], "profiles": len(cleaned["profiles"])}, ensure_ascii=False))
        return 0 if cleaned["status"] == "PASS" else 1
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {redact(str(exc))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
