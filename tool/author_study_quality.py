#!/usr/bin/env python3
"""对比两个模型的自动写作指标，不生成真人文学评分。"""
import argparse
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

from author_study_common import (
    ROOT,
    SCHEMA_VERSION,
    count_words,
    load_jsonl,
    redact,
    require_id,
    text_sha256,
    utc_now,
    write_json_atomic,
    write_text_atomic,
)

SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from human_eval_correlation import metrics_of  # noqa: E402

METRIC_KEYS = (
    "fanqie_score",
    "thrill_per_k",
    "surge_per_k",
    "side_reaction_per_k",
    "has_hook",
    "dialogue_ratio",
    "filler_percent",
    "cliche_per_k",
    "sent_len_avg",
    "ai_depth_level",
)


def duplicate_sentence_rate(text):
    sentences = [part.strip() for part in re.split(r"[。！？!?]+", text) if len(part.strip()) >= 4]
    if not sentences:
        return 0.0
    counts = Counter(sentences)
    return round(sum(count - 1 for count in counts.values()) / len(sentences), 4)


def trigram_similarity(left, right):
    def grams(text):
        normalized = "".join(text.split())
        return {normalized[index:index + 3] for index in range(max(0, len(normalized) - 2))}

    left_grams = grams(left)
    right_grams = grams(right)
    if not left_grams or not right_grams:
        return 0.0
    return round(len(left_grams & right_grams) / len(left_grams | right_grams), 4)


def near_duplicate_pairs(rows, threshold=0.85):
    pairs = []
    for index, left in enumerate(rows):
        for right in rows[index + 1:]:
            similarity = trigram_similarity(left["content"], right["content"])
            if similarity >= threshold:
                pairs.append({
                    "sample_a": left["sample_id"],
                    "sample_b": right["sample_id"],
                    "similarity": similarity,
                })
    return pairs


def latest_ok_samples(root, run_id):
    rows = [row for row in load_jsonl(root / "samples.jsonl") if row.get("run_id") == run_id and row.get("status") == "ok"]
    latest = {}
    for row in rows:
        latest[row.get("sample_id", "?")] = row
    return list(latest.values())


def aggregate(rows):
    if not rows:
        return {}
    result = {
        "samples": len(rows),
        "words_avg": round(statistics.mean(row["words"] for row in rows), 2),
        "words_median": statistics.median(row["words"] for row in rows),
        "duplicate_sentence_rate_avg": round(statistics.mean(row["duplicate_sentence_rate"] for row in rows), 4),
        "hook_rate": round(statistics.mean(row["metrics"]["has_hook"] for row in rows), 4),
    }
    for key in METRIC_KEYS:
        values = [row["metrics"][key] for row in rows]
        result[key] = {
            "avg": round(statistics.mean(values), 4),
            "median": round(statistics.median(values), 4),
            "min": min(values),
            "max": max(values),
        }
    return result


def analyze(root, args):
    rows = latest_ok_samples(root, args.run_id)
    by_model = defaultdict(list)
    for row in rows:
        content = row.get("content") or ""
        if not content and row.get("text_file"):
            path = root / row["text_file"]
            if path.is_file():
                content = path.read_text(encoding="utf-8")
        metrics = metrics_of(content)
        by_model[row.get("profile", "unknown")].append({
            "sample_id": row.get("sample_id", "?"),
            "prompt_id": row.get("prompt_id", "?"),
            "repeat": row.get("repeat", 0),
            "content": content,
            "words": count_words(content),
            "metrics": metrics,
            "duplicate_sentence_rate": duplicate_sentence_rate(content),
            "content_sha256": text_sha256("".join(content.split())),
        })
    missing = [name for name in (args.model_a, args.model_b) if not by_model.get(name)]
    if missing:
        raise ValueError("缺少模型样本: " + ", ".join(missing))
    pairs = []
    right_index = {(row["prompt_id"], row["repeat"]): row for row in by_model[args.model_b]}
    for left in sorted(by_model[args.model_a], key=lambda row: (row["prompt_id"], row["repeat"], row["sample_id"])):
        right = right_index.get((left["prompt_id"], left["repeat"]))
        if not right:
            continue
        pairs.append({
            "prompt_id": left["prompt_id"],
            "repeat": left["repeat"],
            "model_a_sample": left["sample_id"],
            "model_b_sample": right["sample_id"],
            "words_a": left["words"],
            "words_b": right["words"],
            "fanqie_a": left["metrics"]["fanqie_score"],
            "fanqie_b": right["metrics"]["fanqie_score"],
            "ai_depth_a": left["metrics"]["ai_depth_level"],
            "ai_depth_b": right["metrics"]["ai_depth_level"],
            "trigram_similarity": trigram_similarity(left["content"], right["content"]),
        })
    models = {}
    for name in (args.model_a, args.model_b):
        rows_for_model = by_model[name]
        hashes = Counter(row["content_sha256"] for row in rows_for_model)
        models[name] = aggregate(rows_for_model)
        models[name]["exact_duplicate_groups"] = [
            {"count": count, "sample_ids": [row["sample_id"] for row in rows_for_model if row["content_sha256"] == digest]}
            for digest, count in hashes.items()
            if count > 1
        ]
        models[name]["near_duplicate_pairs"] = near_duplicate_pairs(rows_for_model)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": utc_now(),
        "study_id": args.study_id,
        "run_id": args.run_id,
        "model_a": args.model_a,
        "model_b": args.model_b,
        "models": models,
        "pairs": pairs,
        "caveat": "全部为机器指标，只反映规则与文本统计，不代表真人可读性或文学质量。",
    }


def render_markdown(report):
    lines = [
        "# 模型自动质量对比",
        "",
        f"- 轮次：`{report['run_id']}`",
        f"- 对比：`{report['model_a']}` vs `{report['model_b']}`",
        f"- 限制：{report['caveat']}",
        "",
        "| 模型 | 样本 | 平均字数 | 番茄分 | AI味等级 | 水段率 | 套话/千字 | 对白占比 | 钩子率 | 重复句率 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in (report["model_a"], report["model_b"]):
        item = report["models"][name]
        lines.append(
            f"| {name} | {item['samples']} | {item['words_avg']} | {item['fanqie_score']['avg']} | "
            f"{item['ai_depth_level']['avg']} | {item['filler_percent']['avg']} | {item['cliche_per_k']['avg']} | "
            f"{item['dialogue_ratio']['avg']} | {item['hook_rate']:.1%} | {item['duplicate_sentence_rate_avg']:.1%} |"
        )
    for name in (report["model_a"], report["model_b"]):
        item = report["models"][name]
        if item["near_duplicate_pairs"]:
            lines.append(f"- {name} 近似重复对：{len(item['near_duplicate_pairs'])}（3-gram 相似度 ≥85%）")
    lines.extend([
        "",
        "## 同题相似度",
        "",
        "| 场景 | 轮次 | A 字数 | B 字数 | A 番茄分 | B 番茄分 | A AI味 | B AI味 | 3-gram 相似度 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for pair in report["pairs"]:
        lines.append(
            f"| {pair['prompt_id']} | {pair['repeat']} | {pair['words_a']} | {pair['words_b']} | "
            f"{pair['fanqie_a']} | {pair['fanqie_b']} | {pair['ai_depth_a']} | {pair['ai_depth_b']} | "
            f"{pair['trigram_similarity']:.1%} |"
        )
    return "\n".join(lines) + "\n"


def build_parser():
    parser = argparse.ArgumentParser(description="作者研究模型自动质量对比")
    parser.add_argument("--study-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--model-a", default="intern-flash")
    parser.add_argument("--model-b", default="bailu")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "data" / "author-study")
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-markdown", type=Path)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        require_id(args.study_id, "study_id")
        require_id(args.run_id, "run_id")
        if args.model_a == args.model_b:
            raise ValueError("两个模型名不能相同")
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
            print(json.dumps({"ok": True, "pairs": len(cleaned["pairs"])}, ensure_ascii=False))
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {redact(str(exc))}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
