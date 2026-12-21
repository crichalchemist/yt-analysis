"""Send one request through the person's own Claude Code, on the account they chose."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from pathlib import Path
from typing import NamedTuple

TIMEOUT = 240
SECRETS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
ACCOUNT_TROUBLE = re.compile(r"hit your .*limit|usage limit|invalid api key|/login|not logged in", re.IGNORECASE)


class AccountError(Exception):
    """Sign-in, billing or a usage limit. No other request will work, so stop the run."""


class RequestError(Exception):
    """This request failed. Others may still work."""


class Reply(NamedTuple):
    answers: dict
    model: str
    limit_used: float | None  # share of the plan's fullest limit, 0 to 1


def ask(content: list[dict], schema: dict, system: str, billing: str) -> Reply:
    """Ask for answers that fit the schema. Billing is "subscription" or "api-key"."""
    env = dict(os.environ)
    if billing == "subscription":
        # An API key outranks the subscription login, so it would be billed without a word.
        for name in SECRETS:
            env.pop(name, None)
    command = [
        "claude", "-p", "--safe-mode", "--strict-mcp-config", "--no-session-persistence", "--tools", "",
        "--model", "sonnet", "--system-prompt", system, "--input-format", "stream-json",
        "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(schema),
    ]
    message = json.dumps({"type": "user", "message": {"role": "user", "content": content}})
    try:
        done = subprocess.run(
            command, input=message, env=env, timeout=TIMEOUT, capture_output=True, encoding="utf-8", errors="replace",
            start_new_session=True,  # Ctrl-C would otherwise kill a request that's already being billed
        )
    except subprocess.TimeoutExpired as error:
        raise RequestError(f"Claude took longer than {TIMEOUT} seconds to answer") from error
    except FileNotFoundError as error:
        raise AccountError("Claude Code isn't installed") from error
    return _read(done, billing)


def _read(done: subprocess.CompletedProcess, billing: str) -> Reply:
    init, result, limit_used = {}, {}, None
    for line in done.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            init = event
        elif event.get("type") == "rate_limit_event":
            windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
            used = [w["utilization"] for w in windows.values() if w.get("utilization") is not None]
            limit_used = max(used) if used else limit_used
        elif event.get("type") == "result":
            result = event

    # The subtype still says "success" when a sign-in fails, so go by is_error.
    if result.get("is_error") or done.returncode or not result:
        reason = str(result.get("result") or done.stderr.strip() or f"Claude stopped with code {done.returncode}")
        if result.get("api_error_status") in (401, 403, 429) or ACCOUNT_TROUBLE.search(reason):
            raise AccountError(reason)
        raise RequestError(reason)

    key_source = init.get("apiKeySource") or "none"
    if (key_source == "none") != (billing == "subscription"):
        billed = "your Claude subscription" if key_source == "none" else f"an API key ({key_source})"
        raise AccountError(f"You chose {billing}, but Claude Code billed {billed}")
    if "structured_output" not in result:
        raise RequestError("Claude's reply didn't include any answers")
    return Reply(result["structured_output"], init.get("model", ""), limit_used)


def image_block(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = "webp"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        kind = "png"
    else:
        kind = "jpeg"
    source = {"type": "base64", "media_type": f"image/{kind}", "data": base64.b64encode(data).decode()}
    return {"type": "image", "source": source}
