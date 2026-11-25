#!/usr/bin/env python3
"""Validate Flutter LCOV coverage and required production files."""
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQUIRED_FILES = {
    "lib/core/security/secret_store.dart",
    "lib/models/llm_config.dart",
    "lib/models/novel.dart",
    "lib/ai_pipeline/services/pipeline_storage.dart",
    "lib/ai_pipeline/services/composite_quality_gate.dart",
    "lib/storage/app_database.dart",
    "lib/storage/chapter_repository.dart",
    "lib/storage/chapter_snapshot_service.dart",
    "lib/storage/novel_repository.dart",
    "lib/storage/setting_repository.dart",
    "lib/engine/quality/novel_quality_checker.dart",
    "lib/engine/quality/fanqie_gate_checker.dart",
}


def read_lcov(path):
    text = path.read_text(encoding="utf-8")
    covered = set()
    hit = total = 0
    current = None
    current_hit = current_total = None
    for line in text.splitlines():
        if line.startswith("SF:"):
            if current is not None:
                if current_hit is None or current_total is None:
                    raise ValueError(f"LCOV record missing LF/LH: {current}")
                raise ValueError(f"LCOV record missing end_of_record: {current}")
            current = line[3:].replace("\\", "/").removeprefix("./")
            if not current:
                raise ValueError("LCOV record has an empty source path")
            covered.add(current)
            current_hit = current_total = None
        elif line.startswith("LF:"):
            if current is None or current_total is not None:
                raise ValueError("LCOV LF appears outside a record or more than once")
            current_total = int(line[3:])
        elif line.startswith("LH:"):
            if current is None or current_hit is not None:
                raise ValueError("LCOV LH appears outside a record or more than once")
            current_hit = int(line[3:])
        elif line == "end_of_record":
            if current is None or current_hit is None or current_total is None:
                raise ValueError("LCOV end_of_record does not close a complete record")
            if current_hit is not None and current_total is not None:
                if current_hit < 0 or current_total < 0 or current_hit > current_total:
                    raise ValueError(f"Invalid LCOV counts for {current}: {current_hit}/{current_total}")
                hit += current_hit
                total += current_total
            current = None
            current_hit = current_total = None
    if current is not None:
        if current_hit is None or current_total is None:
            raise ValueError(f"LCOV record missing LF/LH: {current}")
        raise ValueError(f"LCOV record missing end_of_record: {current}")
    return covered, hit, total


def coverage_errors(path, minimum=80.0, required=REQUIRED_FILES):
    if not path.is_file():
        return [f"coverage file missing: {path}"]
    try:
        covered, hit, total = read_lcov(path)
    except (OSError, UnicodeError, ValueError) as exc:
        return [f"invalid coverage file: {exc}"]
    errors = []
    if total <= 0:
        errors.append("coverage denominator is zero")
    elif hit / total * 100 < minimum:
        errors.append(f"coverage {hit / total * 100:.1f}% is below {minimum:.1f}%")
    missing = sorted(set(required) - covered)
    if missing:
        errors.append("required production files missing from coverage: " + ", ".join(missing))
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lcov", type=Path, default=ROOT / "coverage" / "lcov.info")
    parser.add_argument("--minimum", type=float, default=80.0)
    args = parser.parse_args(argv)
    errors = coverage_errors(args.lcov, args.minimum)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    covered, hit, total = read_lcov(args.lcov)
    print(f"Lines hit: {hit} / {total}")
    print(f"Coverage: {hit / total * 100:.1f}%")
    print(f"LCOV source files: {len(covered)}")
    print(f"Required production files: {len(REQUIRED_FILES)} / {len(REQUIRED_FILES)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
