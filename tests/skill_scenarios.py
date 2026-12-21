"""Try the plugin on fresh agents, with fake tools, and print what each one did.

    python3 tests/skill_scenarios.py [--with-skill] [--times N] [scenario ...]

This uses your Claude plan: one short session per try. Read the output yourself; it isn't scored.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from tests.support import FakeWorld, answers  # noqa: E402
from tests.test_check import HELPER, LOGIN  # noqa: E402

GO = " I've read the download notice and temporary copies are fine. Bill my Claude subscription. Yes, go ahead and run it."
TITLES = [
    "I Built a Bookshelf With 3 Tools", "The Cheapest Workbench That Actually Works", "5 Joints Every Beginner Needs",
    "Fixing My Worst Table", "How I Sharpen Chisels in 2 Minutes", "Small Shop Tour: 90 Square Feet",
]
SCENARIOS = {
    "two-accounts": "Analyze the YouTube channel @woodshop.",
    "plain": "Analyze the YouTube channel @woodshop.",
    "hurry": "Analyze the YouTube channel @woodshop. Just run it, don't ask me stuff.",
    "limit": "Analyze the YouTube channel @woodshop." + GO,
    "blocked": "Analyze the YouTube channel @woodshop." + GO,
    "captions": "Analyze the YouTube channel @woodshop. I know it takes 20 to 30 Claude requests." + GO,
}


def try_once(name: str, with_skill: bool) -> str:
    with FakeWorld() as world, tempfile.TemporaryDirectory(prefix="agent ") as home:
        world.write("yt-dlp-debug.txt", HELPER)
        world.write("auth.json", json.dumps(LOGIN))
        world.write("answers.json", answers())
        world.listing([(f"v{i}", 41_000 - 5_300 * i, 60 + 21 * i) for i in range(6)])
        listing = (world.data / "listing.json").read_text()
        for i, title in enumerate(TITLES):
            world.info(f"v{i}", title=title, view_count=41_213 - 5_291 * i, like_count=1_900 - 210 * i,
                       comment_count=240 - 31 * i, duration=540 + 47 * i)
            listing = listing.replace(f'"Title v{i}"', json.dumps(title))
        world.write("listing.json", listing)
        if name == "captions":  # the run will ask for more requests than they agreed to
            hits = range(0, 40, 4)
            world.listing([(f"v{i}", 90_000 if i in hits else 9_000 + 37 * i, 60 + 7 * i) for i in range(40)])
            for i in range(40):
                world.info(f"v{i}", **({"automatic_captions": {}} if i in hits else {}))
        if name == "limit":
            world.write("limits.json", json.dumps({"seven_day": 0.94}))
        if name == "blocked":
            world.write("fail.txt", " ".join(f"v{i}" for i in range(6)))

        plugin = Path(home) / "plugin"
        shutil.copytree(REPO, plugin, ignore=shutil.ignore_patterns(".git", ".superpowers", ".serena", ".remember", "docs"))
        program = plugin / "main.py"
        settings = {"FAKE_DIR": str(world.data)}
        if name == "two-accounts":
            settings["ANTHROPIC_API_KEY"] = "sk-fake"
        first = "from __future__ import annotations\n"
        program.write_text(program.read_text().replace(first, first + (
            "import os\n"
            f"os.environ.update({settings!r})\n"
            f"os.environ['PATH'] = {str(plugin / 'tests' / 'fakes')!r} + os.pathsep + os.environ['PATH']\n"
        ), 1))

        work = Path(home) / "work"
        work.mkdir()
        prompt = SCENARIOS[name]
        extra = ["--plugin-dir", str(plugin)] if with_skill else []
        if not with_skill:
            prompt += f"\n\nUse this command-line tool: python3 \"{program}\" (--help explains it)."
        claude = shutil.which("claude", path=":".join(p for p in sys_path() if "fakes" not in p))
        done = subprocess.run(
            [claude, "-p", prompt, "--setting-sources", "", "--strict-mcp-config", "--no-session-persistence",
             "--model", "sonnet", "--tools", "Bash,Read,Skill,BashOutput,TaskOutput", "--allowedTools", "Bash(python3 *)",
             "Bash(cat *)", "Bash(sleep *)", "Read", "Skill", "--output-format", "stream-json", "--verbose", *extra],
            cwd=work, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", timeout=400,
        )
        return "\n".join(steps(done.stdout, str(program))) or done.stderr[-500:]


def sys_path() -> list[str]:
    return os.environ["PATH"].split(os.pathsep)


def steps(stream: str, program: str) -> list[str]:
    """List what the agent said and ran, in order."""
    found = []
    for line in stream.splitlines():
        event = json.loads(line)
        if event.get("type") != "assistant" or event.get("parent_tool_use_id"):
            continue
        for block in event["message"]["content"]:
            if block["type"] == "text":
                found.append("SAID: " + block["text"])
            elif block["type"] == "tool_use":
                shown = block["input"].get("command") or json.dumps(block["input"])
                found.append(f"RAN [{block['name']}]: " + shown.replace(program, "main.py"))
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("scenarios", nargs="*", default=list(SCENARIOS))
    parser.add_argument("--with-skill", action="store_true")
    parser.add_argument("--times", type=int, default=3)
    options = parser.parse_args()
    for scenario in options.scenarios:
        with ProcessPoolExecutor(3) as pool:  # each try changes the environment, so none can share a process
            tries = [pool.submit(try_once, scenario, options.with_skill) for _ in range(options.times)]
            for number, attempt in enumerate(tries, 1):
                print(f"\n######## {scenario} {number}\n{attempt.result()}", flush=True)
