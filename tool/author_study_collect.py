#!/usr/bin/env python3
"""采集作者日报、写作事件并汇总 30 天研究数据。"""
import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from author_study_common import (
    ROOT,
    SCHEMA_VERSION,
    append_jsonl,
    load_jsonl,
    new_id,
    redact,
    require_id,
    utc_now,
    write_json_atomic,
)


def non_negative(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("必须是有限非负数")
    return number


def non_negative_int(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("不能是负数")
    return number


def score_value(value):
    number = int(value)
    if not 0 <= number <= 10:
        raise argparse.ArgumentTypeError("必须是 0～10")
    return number


def chapter_value(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("章节号必须大于 0")
    return number


def study_root(args):
    return Path(args.out_dir) / require_id(args.study_id, "study_id")


def record_diary(args):
    root = study_root(args)
    path = root / "diary.jsonl"
    author_id = require_id(args.author_id, "author_id")
    try:
        date.fromisoformat(args.date)
    except ValueError as exc:
        raise ValueError("date 必须是 YYYY-MM-DD") from exc
    previous = [row for row in load_jsonl(path) if row.get("author_id") == author_id and row.get("date") == args.date]
    if previous and not args.supersede:
        raise ValueError("这一天已经记录过；确认修订请加 --supersede")
    record = {
        "schema_version": SCHEMA_VERSION,
        "entry_id": previous[-1]["entry_id"] if previous else new_id(),
        "recorded_at": utc_now(),
        "study_id": args.study_id,
        "author_id": author_id,
        "date": args.date,
        "kept_words": args.kept_words,
        "writing_minutes": args.writing_minutes,
        "editing_minutes": args.editing_minutes,
        "waiting_minutes": args.waiting_minutes,
        "friction": args.friction.strip(),
        "continue_score": args.continue_score,
        "notes": args.notes.strip(),
    }
    append_jsonl(path, record)
    print(json.dumps({"ok": True, "file": str(path), "entry_id": record["entry_id"]}, ensure_ascii=False))


def record_event(args):
    root = study_root(args)
    if args.payload_file:
        payload = json.loads(Path(args.payload_file).read_text(encoding="utf-8"))
    else:
        payload = json.loads(args.payload_json or "{}")
    if not isinstance(payload, dict):
        raise ValueError("payload 必须是 JSON 对象")
    record = {
        "schema_version": SCHEMA_VERSION,
        "event_id": new_id(),
        "recorded_at": utc_now(),
        "study_id": args.study_id,
        "author_id": require_id(args.author_id, "author_id"),
        "kind": require_id(args.kind, "kind"),
        "chapter": args.chapter,
        "payload": payload,
    }
    path = root / "events.jsonl"
    append_jsonl(path, record)
    print(json.dumps({"ok": True, "file": str(path), "event_id": record["event_id"]}, ensure_ascii=False))


def append_api_call(root, record, secrets=()):
    append_jsonl(Path(root) / "api_calls.jsonl", record, secrets)


def summarize(args):
    root = study_root(args)
    latest = {}
    for row in load_jsonl(root / "diary.jsonl"):
        key = (row.get("author_id"), row.get("date"))
        if key[0] and key[1]:
            latest[key] = row
    by_author = defaultdict(list)
    for row in latest.values():
        by_author[row["author_id"]].append(row)
    authors = []
    for author_id in sorted(by_author):
        rows = sorted(by_author[author_id], key=lambda row: row["date"])
        authors.append({
            "author_id": author_id,
            "recorded_days": len(rows),
            "active_days": sum(
                isinstance(row.get("kept_words"), (int, float)) and row["kept_words"] >= 500
                for row in rows
            ),
            "kept_words": sum(row.get("kept_words") or 0 for row in rows),
            "writing_minutes": round(sum(row.get("writing_minutes") or 0 for row in rows), 1),
            "editing_minutes": round(sum(row.get("editing_minutes") or 0 for row in rows), 1),
            "waiting_minutes": round(sum(row.get("waiting_minutes") or 0 for row in rows), 1),
            "continue_score_avg": round(
                sum(row["continue_score"] for row in rows if row.get("continue_score") is not None)
                / sum(row.get("continue_score") is not None for row in rows),
                2,
            ) if any(row.get("continue_score") is not None for row in rows) else None,
            "last_recorded_date": rows[-1]["date"],
        })
    event_counts = Counter()
    for row in load_jsonl(root / "events.jsonl"):
        event_counts[(row.get("author_id", "?"), row.get("kind", "?"))] += 1
    api_counts = Counter()
    for row in load_jsonl(root / "api_calls.jsonl"):
        api_counts[(row.get("profile", "?"), row.get("status", "?"))] += 1
    report = {
        "schema_version": SCHEMA_VERSION,
        "study_id": args.study_id,
        "generated_at": utc_now(),
        "authors": authors,
        "events": [{"author_id": key[0], "kind": key[1], "count": count} for key, count in sorted(event_counts.items())],
        "api_calls": [{"profile": key[0], "status": key[1], "count": count} for key, count in sorted(api_counts.items())],
    }
    cleaned = redact(report)
    if args.output:
        write_json_atomic(args.output, cleaned)
        print(str(args.output))
    else:
        print(json.dumps(cleaned, ensure_ascii=False, indent=2))


def build_parser():
    parser = argparse.ArgumentParser(description="作者研究数据采集与汇总")
    subparsers = parser.add_subparsers(dest="command", required=True)

    diary = subparsers.add_parser("diary", help="记录作者每日写作日报")
    diary.add_argument("--study-id", required=True)
    diary.add_argument("--author-id", required=True)
    diary.add_argument("--date", required=True)
    diary.add_argument("--kept-words", type=non_negative_int)
    diary.add_argument("--writing-minutes", type=non_negative)
    diary.add_argument("--editing-minutes", type=non_negative)
    diary.add_argument("--waiting-minutes", type=non_negative)
    diary.add_argument("--friction", default="")
    diary.add_argument("--continue-score", type=score_value)
    diary.add_argument("--notes", default="")
    diary.add_argument("--supersede", action="store_true")
    diary.add_argument("--out-dir", type=Path, default=ROOT / "data" / "author-study")
    diary.set_defaults(func=record_diary)

    event = subparsers.add_parser("event", help="记录一次写作事件")
    event.add_argument("--study-id", required=True)
    event.add_argument("--author-id", required=True)
    event.add_argument("--kind", required=True)
    event.add_argument("--chapter", type=chapter_value)
    event.add_argument("--payload-json")
    event.add_argument("--payload-file", type=Path)
    event.add_argument("--out-dir", type=Path, default=ROOT / "data" / "author-study")
    event.set_defaults(func=record_event)

    summary = subparsers.add_parser("summary", help="汇总日报、事件和 API 调用")
    summary.add_argument("--study-id", required=True)
    summary.add_argument("--output", type=Path)
    summary.add_argument("--out-dir", type=Path, default=ROOT / "data" / "author-study")
    summary.set_defaults(func=summarize)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
