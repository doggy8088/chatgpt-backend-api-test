#!/usr/bin/env python3
"""Probe a model through Codex CLI using a temporary, isolated CODEX_HOME.

Codex 0.144+ exchanges the ChatGPT OAuth access token for short-lived agent
identity credentials when required by newer models. The temporary auth copy is
deleted at exit and is never placed under test-data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--auth-file", type=Path, default=Path.home() / ".codex/auth.json")
    parser.add_argument(
        "--models-cache", type=Path, default=Path.home() / ".codex/models_cache.json"
    )
    parser.add_argument("--output-dir", type=Path, default=Path("test-data/cli-results"))
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--mode", choices=("ok", "needle"), default="ok")
    return parser.parse_args()


def validate_auth(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    tokens = data.get("tokens") or {}
    if not isinstance(tokens.get("access_token"), str) or not tokens["access_token"]:
        raise RuntimeError(f"找不到 tokens.access_token：{path}")


def make_prompt(repeat: int, mode: str, label: str) -> tuple[str, str]:
    if repeat < 1:
        raise ValueError("--repeat 必須大於 0")
    if mode == "needle":
        needle = "NEEDLE-7F3A91C2-" + hashlib.sha256(label.encode("utf-8")).hexdigest()[:16]
        prompt = (
            f"最前端識別字是 {needle}。\n"
            + ("x " * repeat)
            + "\n請只回覆最前端識別字，不得使用工具。"
        )
        return prompt, needle
    return ("x " * repeat) + "\n只回覆 OK，不得使用工具。", "OK"


def parse_events(stdout: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def main() -> int:
    args = parse_args()
    validate_auth(args.auth_file)
    prompt, expected_output = make_prompt(args.repeat, args.mode, args.label)
    run_dir = args.output_dir / args.label
    run_dir.mkdir(parents=True, exist_ok=True)
    prompt_path = run_dir / "prompt.txt"
    prompt_path.write_text(prompt, encoding="utf-8")

    command = [
        "codex",
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "--ignore-user-config",
        "--ignore-rules",
        "--json",
        "--model",
        args.model,
        "--sandbox",
        "read-only",
        "--config",
        'approval_policy="never"',
        "--config",
        'model_reasoning_effort="low"',
        "--config",
        'base_instructions="Follow the final user instruction exactly. Do not use tools."',
        "--config",
        'developer_instructions="This is a context-window boundary test."',
        "-",
    ]
    invocation = {
        "command": command,
        "model": args.model,
        "repeat_count": args.repeat,
        "prompt_utf8_bytes": len(prompt.encode("utf-8")),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "mode": args.mode,
        "expected_output": expected_output,
        "auth_source": str(args.auth_file.expanduser()),
        "auth_copied_only_to_ephemeral_temp_dir": True,
    }
    (run_dir / "invocation.json").write_text(
        json.dumps(invocation, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    started = time.monotonic()
    timed_out = False
    with tempfile.TemporaryDirectory(prefix="codex-context-probe-") as temp_home:
        temp_home_path = Path(temp_home)
        shutil.copy2(args.auth_file, temp_home_path / "auth.json")
        os.chmod(temp_home_path / "auth.json", 0o600)
        if args.models_cache.exists():
            shutil.copy2(args.models_cache, temp_home_path / "models_cache.json")
        env = os.environ.copy()
        env["CODEX_HOME"] = temp_home
        try:
            completed = subprocess.run(
                command,
                input=prompt,
                text=True,
                capture_output=True,
                timeout=args.timeout,
                env=env,
                cwd=Path.cwd(),
                check=False,
            )
            return_code = completed.returncode
            stdout = completed.stdout
            stderr = completed.stderr
        except subprocess.TimeoutExpired as error:
            timed_out = True
            return_code = 124
            stdout = error.stdout or ""
            stderr = error.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")

    elapsed = time.monotonic() - started
    (run_dir / "stdout.jsonl").write_text(stdout, encoding="utf-8")
    (run_dir / "stderr.txt").write_text(stderr, encoding="utf-8")
    events = parse_events(stdout)
    completed_events = [event for event in events if event.get("type") == "turn.completed"]
    error_events = [
        event
        for event in events
        if event.get("type") in {"error", "turn.failed"}
        or (event.get("type") == "item.completed" and (event.get("item") or {}).get("type") == "error")
    ]
    usage = completed_events[-1].get("usage") if completed_events else None
    agent_messages = [
        (event.get("item") or {}).get("text")
        for event in events
        if event.get("type") == "item.completed"
        and (event.get("item") or {}).get("type") == "agent_message"
    ]
    output_matches = bool(agent_messages) and agent_messages[-1].strip() == expected_output
    result = {
        "label": args.label,
        "model": args.model,
        "return_code": return_code,
        "timed_out": timed_out,
        "elapsed_seconds": round(elapsed, 3),
        "repeat_count": args.repeat,
        "mode": args.mode,
        "expected_output": expected_output,
        "agent_messages": agent_messages,
        "output_matches": output_matches,
        "prompt_utf8_bytes": len(prompt.encode("utf-8")),
        "usage": usage,
        "errors": error_events,
        "stderr_tail": stderr[-2000:],
        "secrets_persisted_under_test_data": False,
    }
    (run_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if return_code == 0 and usage and not error_events and output_matches else 1


if __name__ == "__main__":
    sys.exit(main())
