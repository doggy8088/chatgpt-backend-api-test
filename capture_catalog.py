#!/usr/bin/env python3
"""Save the selected model's non-secret Codex catalog metadata."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--source", type=Path, default=Path.home() / ".codex/models_cache.json")
    parser.add_argument("--output", type=Path, default=Path("test-data/model-catalog.json"))
    args = parser.parse_args()

    data = json.loads(args.source.read_text(encoding="utf-8"))
    model = next((item for item in data.get("models", []) if item.get("slug") == args.model), None)
    if model is None:
        raise SystemExit(f"模型不在 catalog 中：{args.model}")

    allowed = {
        key: model.get(key)
        for key in (
            "slug",
            "display_name",
            "description",
            "context_window",
            "max_context_window",
            "effective_context_window_percent",
            "use_responses_lite",
            "supported_in_api",
            "supported_reasoning_levels",
            "visibility",
        )
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(allowed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(allowed, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
