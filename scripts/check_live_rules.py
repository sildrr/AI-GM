"""Compile live JSON rules, inspect runtime readiness, optionally export a full pack."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.rule_library import Library, ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--export", type=Path, help="Write an assembled v0.2 RulePack")
    args = parser.parse_args()
    lib = Library(args.root)
    if args.export:
        args.export.parent.mkdir(parents=True, exist_ok=True)
        args.export.write_text(
            json.dumps(
                lib.pack.model_dump(mode="json", exclude_none=True),
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
    from app.rule_capabilities import capabilities

    report = dict(
        capabilities=capabilities(),
        schema_version=lib.pack.schema_version,
        digest=lib.digest,
        ready=sum(v["execution_ready"] for v in lib.status.values()),
        total=len(lib.status),
        definitions=list(lib.status.values()),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ready"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
