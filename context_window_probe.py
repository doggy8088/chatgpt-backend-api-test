#!/usr/bin/env python3
"""Probe a Codex OAuth model with reproducible, non-secret test artifacts.

The script reads the ChatGPT OAuth access token and account id from
~/.codex/auth.json, but never writes either value to disk or stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


DEFAULT_ENDPOINT = "https://chatgpt.com/backend-api/codex/responses"
DEFAULT_MODEL = "gpt-5.6-luna"
SAFE_RESPONSE_HEADERS = {
    "content-type",
    "openai-model",
    "x-request-id",
    "cf-ray",
    "x-ratelimit-limit-requests",
    "x-ratelimit-remaining-requests",
    "x-ratelimit-reset-requests",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--auth-file", type=Path, default=Path.home() / ".codex/auth.json")
    parser.add_argument("--endpoint", default=DEFAULT_ENDPOINT)
    parser.add_argument("--output-dir", type=Path, default=Path("test-data/results"))
    parser.add_argument("--timeout", type=float, default=180.0)
    return parser.parse_args()


def load_auth(path: Path) -> tuple[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    tokens = data.get("tokens") or {}
    access_token = tokens.get("access_token") or data.get("access_token")
    account_id = tokens.get("account_id") or data.get("account_id")
    if not isinstance(access_token, str) or not access_token:
        raise RuntimeError(f"找不到 access_token：{path}")
    if not isinstance(account_id, str) or not account_id:
        raise RuntimeError(f"找不到 account_id：{path}")
    return access_token, account_id


def make_prompt(repeat: int) -> str:
    if repeat < 1:
        raise ValueError("--repeat 必須大於 0")
    # For the current tokenizer, each repeated `x ` is normally one token.
    # The server-reported usage remains the authoritative measurement.
    return ("x " * repeat) + "\n只回覆 OK。"


def make_payload(model: str, prompt: str, cache_key: str) -> dict[str, Any]:
    return {
        "model": model,
        "input": [
            {
                "type": "additional_tools",
                "role": "developer",
                "tools": [],
            },
            {
                "type": "message",
                "role": "developer",
                "content": [
                    {
                        "type": "input_text",
                        "text": "This is a context-window boundary test. Reply with exactly OK.",
                    }
                ],
            },
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": prompt}],
            }
        ],
        "tool_choice": "auto",
        "parallel_tool_calls": False,
        "reasoning": {"effort": "low", "context": "all_turns"},
        "store": False,
        "stream": True,
        "include": ["reasoning.encrypted_content"],
        "prompt_cache_key": cache_key,
        "text": {"verbosity": "low"},
    }


def parse_sse(raw: bytes) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in raw.decode("utf-8", errors="replace").splitlines():
        if not line.startswith("data: "):
            continue
        value = line[6:]
        if value == "[DONE]":
            continue
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events


def find_usage(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    for event in reversed(events):
        response = event.get("response")
        if isinstance(response, dict) and isinstance(response.get("usage"), dict):
            return response["usage"]
        if isinstance(event.get("usage"), dict):
            return event["usage"]
    return None


def find_error(raw: bytes, events: list[dict[str, Any]]) -> Any:
    for event in reversed(events):
        if event.get("type") in {"error", "response.failed"}:
            return event.get("error") or event
        response = event.get("response")
        if isinstance(response, dict) and response.get("error"):
            return response["error"]
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if isinstance(parsed, dict):
        return parsed.get("error") or parsed
    return None


def main() -> int:
    args = parse_args()
    access_token, account_id = load_auth(args.auth_file)
    prompt = make_prompt(args.repeat)
    cache_key = str(uuid.uuid4())
    payload = make_payload(args.model, prompt, cache_key)
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    run_dir = args.output_dir / args.label
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    (run_dir / "request.json").write_bytes(encoded)

    request = Request(
        args.endpoint,
        data=encoded,
        method="POST",
        headers={
            "Authorization": f"Bearer {access_token}",
            "ChatGPT-Account-ID": account_id,
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "x-openai-internal-codex-responses-lite": "true",
            "originator": "codex_cli_rs",
            "User-Agent": "codex-cli/0.144.1 (context-window-probe)",
            "session-id": str(uuid.uuid4()),
            "thread-id": str(uuid.uuid4()),
        },
    )

    started = time.monotonic()
    status = 0
    response_headers: dict[str, str] = {}
    raw = b""
    transport_error: str | None = None
    try:
        with urlopen(request, timeout=args.timeout) as response:
            status = response.status
            response_headers = {
                key.lower(): value
                for key, value in response.headers.items()
                if key.lower() in SAFE_RESPONSE_HEADERS
            }
            raw = response.read()
    except HTTPError as error:
        status = error.code
        response_headers = {
            key.lower(): value
            for key, value in error.headers.items()
            if key.lower() in SAFE_RESPONSE_HEADERS
        }
        raw = error.read()
    except (URLError, TimeoutError) as error:
        transport_error = f"{type(error).__name__}: {error}"

    elapsed = time.monotonic() - started
    (run_dir / "response.raw").write_bytes(raw)
    events = parse_sse(raw)
    usage = find_usage(events)
    error = find_error(raw, events)
    result = {
        "label": args.label,
        "model": args.model,
        "endpoint": args.endpoint,
        "http_status": status,
        "elapsed_seconds": round(elapsed, 3),
        "repeat_count": args.repeat,
        "prompt_utf8_bytes": len(prompt.encode("utf-8")),
        "request_utf8_bytes": len(encoded),
        "request_sha256": hashlib.sha256(encoded).hexdigest(),
        "response_utf8_bytes": len(raw),
        "response_headers": response_headers,
        "usage": usage,
        "error": error,
        "transport_error": transport_error,
        "secrets_persisted": False,
    }
    (run_dir / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if status == 200 and not error else 1


if __name__ == "__main__":
    sys.exit(main())
