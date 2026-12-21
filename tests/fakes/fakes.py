"""Fake yt-dlp and claude. Each takes a call and returns (exit code, output, errors).

Tests run them in-process for speed. The small programs beside this file run the same code as real
commands. Both answer from files in FAKE_DIR and log every call there.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import threading
import time
from pathlib import Path

LOCK = threading.Lock()


def yt_dlp(args: list[str], cwd: Path, env: dict, stdin: str) -> tuple[int, str, str]:
    data = Path(env["FAKE_DIR"])
    _log(data, "yt-dlp", {"args": args})
    if "--flat-playlist" in args:
        return 0, (data / "listing.json").read_text(), ""
    if "--write-info-json" in args:
        video = re.search(r"v=([\w-]+)", args[-1]).group(1)
        if video in _words(data / "fail.txt"):
            return 1, "", f"WARNING: trying again\nERROR: [youtube] {video}: Sign in to confirm you're not a bot\n"
        if video in _words(data / "gone.txt"):
            return 1, "", f"ERROR: [youtube] {video}: Private video. Sign in if you've been granted access to this video\n"
        info = json.loads((data / "info" / f"{video}.json").read_text())
        info["epoch"] = int(time.time())
        (cwd / "info.info.json").write_text(json.dumps(info))
        return 0, "", ""
    if "--load-info-json" in args:
        info = json.loads((cwd / args[args.index("--load-info-json") + 1]).read_text())
        if "--write-thumbnail" in args:
            language = args[args.index("--sub-langs") + 1]
            shutil.copy(data / "captions.vtt", cwd / f"captions.{language}.vtt")
            if info["id"] not in _words(data / "no_thumbnail.txt"):
                (cwd / "thumbnail.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBPVP8 ")
            return 0, "", ""
        if not _offers(info["formats"], args[args.index("-f") + 1]):
            return 1, "", f"ERROR: [youtube] {info['id']}: Requested format is not available\n"
        if time.time() - info["epoch"] > 6 * 3600 or info["id"] in _words(data / "no_copy.txt"):
            (cwd / "copy.mp4.part").write_bytes(b"half")
            return 1, "", "ERROR: unable to download video data: HTTP Error 403: Forbidden\n"
        shutil.copy(data / "clip.mp4", cwd / "copy.mp4")
        return 0, "", ""
    debug = data / "yt-dlp-debug.txt"
    return 2, "", (debug.read_text() if debug.exists() else "") + "yt-dlp: error: You must provide at least one URL.\n"


def claude(args: list[str], cwd: Path, env: dict, stdin: str) -> tuple[int, str, str]:
    data = Path(env["FAKE_DIR"])
    key = env.get("ANTHROPIC_API_KEY")
    if args[:2] == ["auth", "status"]:
        auth = json.loads((data / "auth.json").read_text())
        if key:
            auth.update(loggedIn=True, authMethod="api_key", apiKeySource="ANTHROPIC_API_KEY", subscriptionType=None)
        return (0 if auth["loggedIn"] else 1), json.dumps(auth), ""
    schema = json.loads(args[args.index("--json-schema") + 1])
    with LOCK:
        with open(data / "claude.log", "a") as log:
            log.write(json.dumps({
                "args": args, "input": json.loads(stdin), "fields": list(schema["properties"]),
                "secrets_seen": sorted(k for k in env if k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")),
            }) + "\n")
        number = len((data / "claude.log").read_text().splitlines())
    time.sleep(float(_text(data / "claude_seconds.txt") or 0))
    source = _text(data / "key_source.txt") or ("ANTHROPIC_API_KEY" if key else "none")
    events = [{"type": "system", "subtype": "init", "apiKeySource": source, "model": "claude-sonnet-5-5"}]
    limits = data / "limits.json"
    if limits.exists():
        windows = {name: {"utilization": used, "status": "allowed"} for name, used in json.loads(limits.read_text()).items()}
        events.append({"type": "rate_limit_event", "rate_limit_info": {"status": "allowed", "unifiedWindows": windows}})
    result = {"type": "result", "subtype": "success", "is_error": False, "api_error_status": None, "result": ""}
    fail_from = _text(data / "fail_from.txt")
    if (fail_from and number >= int(fail_from)) or str(number) in _words(data / "fail_only.txt"):
        failure = json.loads((data / "failure.json").read_text())
        events.append({**result, "is_error": True, **failure})
        return 1, _lines(events), ""
    numbered = data / f"answers.{number}.json"
    answers = numbered if numbered.exists() else data / "answers.json"
    if answers.exists():
        everything = json.loads(answers.read_text())
        result["structured_output"] = {name: everything[name] for name in schema["properties"]}
    events.append(result)
    return 0, _lines(events), ""


def ffmpeg(args: list[str], cwd: Path, env: dict, stdin: str) -> tuple[int, str, str]:
    """Reports two scene changes, and writes empty pictures. Only run tests use it; test_watch uses the real one."""
    if "metadata=print" in " ".join(args):
        return 0, "frame:0 pts:3 pts_time:3\nframe:1 pts:5 pts_time:5.5\n", ""
    for number in range(1, int(args[args.index("-frames:v") + 1]) + 1):
        (cwd / args[-1].replace("%d", str(number))).write_bytes(b"\xff\xd8\xff\xe0")
    return 0, "", ""


def _lines(events: list[dict]) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


def _text(path: Path) -> str:
    return path.read_text().strip() if path.exists() else ""


def _offers(formats: list[dict], wanted: str) -> bool:
    """Say whether any format is small enough, for filters like wv[height<=144]/wv[width<=144]."""
    limits = re.findall(r"wv\[(height|width)<=(\d+)\]", wanted)
    return any(f.get("vcodec", "none") != "none" and f[side] <= int(most) for f in formats for side, most in limits)


def _words(path: Path) -> list[str]:
    return path.read_text().split() if path.exists() else []


def _log(data: Path, program: str, entry: dict) -> None:
    with LOCK, open(data / f"{program}.log", "a") as log:
        log.write(json.dumps(entry) + "\n")


def as_program(fake) -> None:
    import os

    stdin = "" if sys.stdin.isatty() else sys.stdin.read()
    code, out, err = fake(sys.argv[1:], Path.cwd(), dict(os.environ), stdin)
    sys.stdout.write(out)
    sys.stderr.write(err)
    sys.exit(code)
