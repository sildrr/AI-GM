"""Validate authoring packs; never apply them to a campaign."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pydantic import ValidationError
from app.rule_contract import inspect_pack, read_pack


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        raw = read_pack(args.path)
        version = raw.get("schema_version") if isinstance(raw, dict) else None
        if version == "0.2.0":
            from app.rule_contract_v2 import inspect_pack as inspect_v2

            result = inspect_v2(raw)
        elif version == "0.1.0":
            result = inspect_pack(raw)
        else:
            raise ValueError("Unsupported rule schema version: " + str(version))
    except (OSError, ValueError, ValidationError) as error:
        details = (
            error.errors(include_input=False, include_url=False)
            if isinstance(error, ValidationError)
            else str(error)
        )
        print(
            json.dumps(
                dict(valid=False, error=details), ensure_ascii=False, default=str
            )
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
