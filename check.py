"""Check that the tools are ready, and say which account would be billed. Costs nothing."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

HELPER_GUIDE = "https://github.com/yt-dlp/yt-dlp/wiki/EJS"
CLAUDE_GUIDE = "https://code.claude.com/docs"


def check() -> dict:
    paths = {name: shutil.which(name) for name in ("yt-dlp", "ffmpeg", "claude")}
    problems = [
        {"what": f"{name} isn't installed", "fix": _install(name, paths)}
        for name in ("yt-dlp", "ffmpeg") if not paths[name]
    ]
    usable = []
    try:
        if paths["yt-dlp"] and not _helper_works():
            problems.append({
                "what": "yt-dlp can't use its JavaScript helper, so some YouTube videos won't download",
                "fix": _helper_fix(paths["yt-dlp"]),
            })
        if not paths["claude"]:
            problems.append({"what": "Claude Code isn't installed", "fix": f"Install it from {CLAUDE_GUIDE}"})
        else:
            usable = accounts()
            if not usable:
                problems.append({"what": "Claude Code isn't signed in", "fix": "claude auth login"})
    except subprocess.TimeoutExpired as slow:
        name = slow.cmd if isinstance(slow.cmd, str) else slow.cmd[0]
        problems.append({"what": f"{name} took too long to answer", "fix": "Try again when the computer is less busy"})
    return {"ok": not problems, "problems": problems, "accounts": usable}


def accounts() -> list[dict]:
    """List every usable account, starting with the one Claude Code would pick by itself."""
    usable = []
    if os.environ.get("ANTHROPIC_API_KEY"):
        usable.append({"billing": "api-key", "name": "the API key in ANTHROPIC_API_KEY"})
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    done = subprocess.run(["claude", "auth", "status"], env=env, stdin=subprocess.DEVNULL, timeout=60,
                          capture_output=True, encoding="utf-8")
    try:
        status = json.loads(done.stdout)
    except ValueError:
        status = {}
    # The status also holds the person's email and organization. Read only these fields.
    if status.get("loggedIn") and status.get("authMethod") == "claude.ai":
        plan = (status.get("subscriptionType") or "").title()
        usable.append({"billing": "subscription", "name": " ".join(f"your Claude {plan} plan".split())})
    return usable


def _helper_works() -> bool:
    """yt-dlp reports its helper before complaining that it was given no video, so this contacts nobody."""
    done = subprocess.run(["yt-dlp", "--ignore-config", "-v"], stdin=subprocess.DEVNULL, timeout=120,
                          capture_output=True, encoding="utf-8", errors="replace")
    libraries = re.search(r"Optional libraries: (.*)", done.stderr)
    runtimes = re.search(r"JS runtimes: (.*)", done.stderr)
    return bool(libraries and "yt_dlp_ejs" in libraries[1] and runtimes and runtimes[1].strip() != "none")


def _helper_fix(yt_dlp: str) -> str:
    manager = _manager_of(yt_dlp)
    if manager == "port":
        # MacPorts can install the helper for a different Python than the one yt-dlp runs on.
        version = re.search(r"python(\d)\.(\d+)", _first_line(yt_dlp))
        variant = f" +python{version[1]}{version[2]}" if version else ""
        return f"sudo port install yt-dlp-ejs{variant}"
    if manager == "brew":
        return "brew reinstall yt-dlp"
    return f"Follow {HELPER_GUIDE}"


def _first_line(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as program:
        return program.readline()


def _install(name: str, paths: dict) -> str:
    commands = {"brew": f"brew install {name}", "port": f"sudo port install {name}"}
    in_use = {_manager_of(path) for tool, path in paths.items() if path and tool != "claude"} - {None}
    available = [m for m in ("brew", "port") if shutil.which(m) and (not in_use or m in in_use)]
    if not available:
        return f"Install Homebrew from https://brew.sh, then run: {commands['brew']}"
    return ", or ".join(commands[m] for m in available)


def _manager_of(path: str) -> str | None:
    if path.startswith("/opt/local/"):
        return "port"
    if path.startswith("/opt/homebrew/") or (path.startswith("/usr/local/") and shutil.which("brew")):
        return "brew"
    return None
