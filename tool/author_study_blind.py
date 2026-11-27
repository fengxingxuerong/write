#!/usr/bin/env python3
"""把章节或模型样本转成隐藏来源信息的盲审包。"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from author_study_common import (
    ROOT,
    SCHEMA_VERSION,
    count_words,
    load_jsonl,
    redact,
    require_id,
    text_sha256,
    write_jsonl_atomic,
    write_text_atomic,
)


def load_sources(path):
    sources = []
    seen = set()
    for row in load_jsonl(path):
        source_id = row.get("sample_id", row.get("id"))
        if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > 240:
            raise ValueError("每行必须包含非空 sample_id/id，长度不超过 240")
        if source_id in seen:
            raise ValueError(f"来源 id 重复: {source_id}")
        seen.add(source_id)
        if "text" in row:
            text = row["text"]
        elif row.get("file"):
            source_file = Path(row["file"])
            if not source_file.is_absolute():
                source_file = path.parent / source_file
            text = source_file.read_text(encoding="utf-8")
        else:
            raise ValueError(f"来源 {source_id} 缺少 text/file")
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"来源 {source_id} 正文为空")
        sources.append((source_id, text))
    if not sources:
        raise ValueError("输入文件没有样本")
    return sources


def build(args):
    salt = os.environ.get(args.salt_env, "")
    if len(salt) < 8:
        raise ValueError(f"环境变量 {args.salt_env} 未设置或少于 8 位")
    out_dir = Path(args.out_dir)
    mapping_path = Path(args.mapping)
    if mapping_path.resolve().is_relative_to(out_dir.resolve()):
        raise ValueError("映射文件必须放在盲审包目录之外")
    sources = load_sources(args.input)
    existing_manifest = load_jsonl(out_dir / "manifest.jsonl")
    existing_by_blind = {row.get("blind_id"): row for row in existing_manifest}
    existing_ratings = load_jsonl(out_dir / "ratings_template.jsonl")
    rated_blind = {row.get("blind_id") for row in existing_ratings}
    existing_mapping = load_jsonl(mapping_path)
    mapped_sources = {}
    for row in existing_mapping:
        source_id = row.get("source_id")
        if source_id in mapped_sources and mapped_sources[source_id] != row.get("blind_id"):
            raise ValueError(f"映射文件中来源 {source_id} 有冲突")
        mapped_sources[source_id] = row.get("blind_id")
    manifest = list(existing_manifest)
    mapping = list(existing_mapping)
    ratings = list(existing_ratings)
    used_blind = set()
    for source_id, text in sources:
        blind_id = hashlib.sha256((salt + "\0" + source_id).encode("utf-8")).hexdigest()[:16]
        if blind_id in used_blind:
            raise ValueError("盲审 id 碰撞，请更换 salt")
        used_blind.add(blind_id)
        if source_id in mapped_sources and mapped_sources[source_id] != blind_id:
            raise ValueError(f"来源 {source_id} 已绑定到其他盲审 id；请保持 salt 不变")
        digest = text_sha256(text)
        prior = existing_by_blind.get(blind_id)
        if prior and prior.get("sha256") != digest:
            raise ValueError(f"盲审文件 {blind_id} 已存在且内容不同")
        relative_file = f"texts/{blind_id}.txt"
        target = out_dir / relative_file
        if target.exists() and text_sha256(target.read_text(encoding="utf-8")) != digest:
            raise ValueError(f"盲审文件 {blind_id} 已存在且内容不同")
        write_text_atomic(target, text)
        if source_id not in mapped_sources:
            mapping.append({
                "schema_version": SCHEMA_VERSION,
                "source_id": source_id,
                "blind_id": blind_id,
                "sha256": digest,
            })
        if prior:
            manifest = [row for row in manifest if row.get("blind_id") != blind_id]
        manifest.append({
            "schema_version": SCHEMA_VERSION,
            "blind_id": blind_id,
            "file": relative_file,
            "words": count_words(text),
            "sha256": digest,
        })
        if blind_id not in rated_blind:
            ratings.append({
                "schema_version": SCHEMA_VERSION,
                "blind_id": blind_id,
                "human": None,
                "rater": "",
                "human_dims": {},
                "note": "",
            })
            rated_blind.add(blind_id)
    manifest.sort(key=lambda row: row["blind_id"])
    ratings.sort(key=lambda row: row["blind_id"])
    write_jsonl_atomic(out_dir / "manifest.jsonl", manifest)
    write_jsonl_atomic(out_dir / "ratings_template.jsonl", ratings)
    write_jsonl_atomic(mapping_path, mapping)
    print(json.dumps({
        "ok": True,
        "out_dir": str(out_dir),
        "mapping": str(mapping_path),
        "samples": len(manifest),
        "new_samples": len(mapping) - len(existing_mapping),
    }, ensure_ascii=False))


def build_parser():
    parser = argparse.ArgumentParser(description="生成隐藏作者、模型、工具与机器分的盲审包")
    parser.add_argument("--study-id", required=True)
    parser.add_argument("--input", type=Path, required=True, help="JSONL，每行包含 sample_id/id 和 text/file")
    parser.add_argument("--mapping", type=Path, required=True, help="来源映射，必须位于盲审包之外")
    parser.add_argument("--salt-env", default="INKSMITH_BLIND_SALT")
    parser.add_argument("--out-dir", type=Path, default=None)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.out_dir:
        args.out_dir = ROOT / "data" / "author-study" / args.study_id / "blind"
    try:
        require_id(args.study_id, "study_id")
        build(args)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {redact(str(exc))}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
