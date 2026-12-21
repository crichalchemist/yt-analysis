"""Scan a YouTube channel, then watch and label its strong and weak videos.

    python3 main.py check                 are the tools ready, and who would be billed?
    python3 main.py scan @channel         choose videos; bills nothing
    python3 main.py run FOLDER ...        watch and label them; safe to stop and run again
    python3 main.py status FOLDER         what's done so far
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import shlex
import signal
import sqlite3
import subprocess
import sys
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator, NamedTuple

import check
import index
from acquire import FetchError, fetch_captions, fetch_info, list_channel
from ask_claude import AccountError, Reply, RequestError
from captions import Line, parse_vtt, words_per_minute
from choose import LARGEST_GROUP, MOST_REPEATS, YOUNGEST_DAYS, Plan, eligible, make_plan, request_range
from extract import RepeatBudget, input_hash, label, load_checklist
from watch import Watched, delete_copies, watch

DONE, STOPPED, PAUSED = 0, 1, 3
AT_ONCE = 3
FAILURES_IN_A_ROW = 3
SMALLEST_GROUP = 10
LIMIT_WARNING = 0.9
# These reasons belong to one video. Anything else might mean YouTube is refusing everything.
ONE_VIDEO = re.compile(r"private|unavailable|not available|removed|terminated|confirm your age|members|copyright", re.I)
EVERY_VIDEO = re.compile(r"try again later|rate.?limit|not a bot", re.I)


class Stop(Exception):
    """Something no other video would survive. The message is the reason."""


class Pause(Exception):
    """The person should decide before this goes on. The message says what and how."""


class Ready(NamedTuple):
    """A chosen video whose captions are saved."""

    id: str
    title: str
    lines: list[Line]
    has_label: bool = False
    finished: bool = False
    images_only: bool = False  # its copy couldn't be downloaded, so use preview images


class Result(NamedTuple):
    info: dict
    watched: Watched
    answers: dict | None = None  # None when nothing was asked
    reply: Reply | None = None


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="main.py", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check", help="check the tools and accounts; bills nothing")

    scan_ = commands.add_parser("scan", help="choose videos and estimate the cost; bills nothing")
    scan_.add_argument("channel", help="a handle or link, such as @name")
    scan_.add_argument("--out", type=Path, default=Path("yt-analysis"), help="where results go (default: yt-analysis)")

    run_ = commands.add_parser("run", help="watch and label the chosen videos; resumes where it stopped")
    run_.add_argument("folder", type=Path, help="the folder that scan printed")
    run_.add_argument("--billing", required=True, choices=["subscription", "api-key"], help="the account to bill")
    run_.add_argument(
        "--frames", required=True, choices=["copies", "preview"],
        help="copies: download a temporary copy of each video and count its cuts\n"
             "preview: use YouTube's progress-bar images, without cut counts",
    )
    run_.add_argument("--past-limit-warning", action="store_true", help="continue when the plan's limit is over 90%% used")

    for command in (scan_, run_):
        command.add_argument("--browser", help="let yt-dlp use this browser's YouTube cookies, such as chrome")
    commands.add_parser("status", help="report what's done so far").add_argument("folder", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            found = check.check()
            print(json.dumps(found, indent=2))
            return DONE if found["ok"] else STOPPED
        if args.command == "scan":
            return scan(args.channel, args.out, args.browser)
        conn = _open_scanned(args.folder)
        if args.command == "status":
            print(describe(conn))
            return DONE
        return Run(conn, args).go()
    except (Stop, ValueError, FetchError) as problem:
        say(problem)
    except KeyboardInterrupt:
        say("Stopped.")
    return STOPPED


def say(message: object) -> None:
    """Print, but never let a closed terminal interrupt the saving of paid work."""
    try:
        print(message, flush=True)
    except (OSError, ValueError):
        sys.stdout = open(os.devnull, "w")


@contextlib.contextmanager
def only_one_at_a_time(folder: Path) -> Iterator[None]:
    """Two runs on one channel would pay for the same labels twice."""
    with open(folder / "in-use.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Stop(f"A run is already working on {folder}. Wait for it to finish, or stop it first.") from None
        yield


def _open_scanned(folder: Path) -> sqlite3.Connection:
    if not (folder / "channel.db").exists():
        raise Stop(f"{folder} has no scan yet. Run this first: {_command('scan', '@channel')}")
    return index.open_db(folder / "channel.db")


def _command(*args: object) -> str:
    return " ".join(["python3", shlex.quote(str(Path(__file__).resolve())), *(shlex.quote(str(a)) for a in args)])


def scan(channel_text: str, out: Path, browser: str | None) -> int:
    channel = list_channel(channel_text, browser)
    plan = make_plan(channel.videos)
    if not plan.recent:
        print(f"There's nothing to analyze on {channel.name}: it has {len(channel.videos)} regular videos, and none "
              f"is public and at least {YOUNGEST_DAYS} days old. Shorts and livestreams aren't included.")
        return STOPPED
    folder = out / channel.handle
    conn = index.open_db(folder / "channel.db")
    with only_one_at_a_time(folder):
        index.save_scan(conn, channel, plan)

    print(f"Channel: {channel.name} (@{channel.handle})")
    print(f"Folder: {folder}")
    print(f"Videos: {len(channel.videos)} scanned, {len(eligible(channel.videos))} public and at least "
          f"{YOUNGEST_DAYS} days old")
    if plan.mode == "compare":
        print(f"Comparing: {plan.target} strong and {plan.target} weak videos, each judged against its neighbors")
    else:
        print(f"Too few videos to compare strong with weak. The run looks at up to {plan.target} recent ones instead, "
              "and can only describe habits, not what works.")
    fewest, most = _requests_left(conn, folder, plan)
    if not most:
        print("Nothing left to label: every chosen video is done.")
        return DONE
    print(f"Claude requests: {fewest} to {most}, one per video plus up to {MOST_REPEATS} repeat questions")
    found = check.check()
    for account in found["accounts"]:
        print(f"Can be billed to: {account['name']} (--billing {account['billing']})")
    for problem in found["problems"]:
        print(f"Fix before running: {problem['what']}. {problem['fix']}")
    print("Downloads: --frames copies saves a small, silent copy of each video, measures it, then deletes it. "
          "YouTube's terms don't allow downloads without permission. --frames preview uses YouTube's progress-bar "
          "images instead, and can't count cuts.")
    print("Nothing has been billed or downloaded yet.")
    return DONE


def _requests_left(conn: sqlite3.Connection, folder: Path, plan: Plan) -> tuple[int, int]:
    channel, _ = index.load_scan(conn)
    titles, checklist = {video.id: video.title for video in channel.videos}, load_checklist()
    groups = [plan.strong, plan.weak] if plan.mode == "compare" else [plan.recent]
    done = sum(
        min(plan.target, sum(bool(saved_label(conn, folder, video, titles[video], checklist)) for video in group))
        for group in groups
    )
    return request_range(plan, done)


def saved_label(conn: sqlite3.Connection, folder: Path, video_id: str, title: str, checklist: dict) -> list[Line] | None:
    """Return the video's captions if it has a label that still fits its title, captions and questions."""
    saved = sorted((folder / "videos" / video_id).glob("captions.*.vtt"))
    if not saved:
        return None
    lines = parse_vtt(saved[0].read_text(encoding="utf-8"))
    fits = any(index.has_label(conn, video_id, input_hash(checklist, title, lines, source)) for source in ("copy", "preview"))
    return lines if fits else None


class Run:
    """One run over a scanned channel. Only the main thread touches the database."""

    def __init__(self, conn: sqlite3.Connection, args: argparse.Namespace) -> None:
        self.conn = conn
        self.folder: Path = args.folder.resolve()  # so the resume command works from any folder
        self.billing: str = args.billing
        self.frames: str = args.frames
        self.browser: str | None = args.browser
        self.past_limit_warning: bool = args.past_limit_warning
        self.channel, self.plan = index.load_scan(conn)
        self.titles = {video.id: video.title for video in self.channel.videos}
        self.checklist = load_checklist()
        self.repeats = RepeatBudget(MOST_REPEATS)
        self.stop_requested = False
        self.trouble: dict[str, str] = {}  # videos that failed for reasons that may pass
        self.failures = 0  # in a row
        self.copy_failures = 0  # in a row
        self.last_copy_problem = ""
        self.without_copy: list[Ready] = []
        self.heard_from_claude = False
        self.finished = 0
        self.total = 0

    def go(self) -> int:
        with only_one_at_a_time(self.folder), self.stopping_gently():
            self.check_setup()
            delete_copies(self.folder)
            try:
                with ThreadPoolExecutor(AT_ONCE) as pool:
                    chosen = self.choose(pool)
                    waiting = [video for video in chosen if not video.finished]
                    self.finished, self.total = len(chosen) - len(waiting), len(chosen)
                    self.work_through(pool, waiting)
                    self.label_those_without_copies(pool)
            except Pause as pause:
                say(f"Paused: {pause}")
                return PAUSED
            except (Stop, AccountError) as problem:
                return self.stopped(str(problem))
            finally:
                delete_copies(self.folder)
        if not index.ids_in_state(self.conn, "labeled"):
            return self.stopped("none of the videos could be labeled. The last reason was: "
                                + (list(self.trouble.values()) or ["unknown"])[-1])
        say(describe(self.conn))
        return DONE

    @contextlib.contextmanager
    def stopping_gently(self) -> Iterator[None]:
        """Turn Ctrl-C, a stopped task or a closed terminal into a request to finish what's in progress."""
        def ask_to_stop(*_: object) -> None:
            self.stop_requested = True

        signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
        before = [signal.signal(each, ask_to_stop) for each in signals]
        try:
            yield
        finally:
            for each, handler in zip(signals, before):
                signal.signal(each, handler)

    def check_setup(self) -> None:
        found = check.check()
        if self.billing not in [account["billing"] for account in found["accounts"]] and found["ok"]:
            missing = "ANTHROPIC_API_KEY isn't set" if self.billing == "api-key" else "Claude Code isn't signed in to a plan"
            raise Stop(f"Can't bill {self.billing}: {missing}. Nothing was billed.")
        if not found["ok"]:
            fixes = "\n".join(f"- {problem['what']}. To fix it: {problem['fix']}" for problem in found["problems"])
            raise Stop(f"Not ready to run yet. Nothing was billed.\n{fixes}")

    def stopped(self, reason: str) -> int:
        say(f"Stopped: {reason}")
        if "not a bot" in reason:
            say("YouTube is asking for a sign-in. Waiting an hour often clears it. You can also add --browser NAME, "
                "which lets yt-dlp read that browser's YouTube cookies.")
        say(f"Finished labels are saved. To pick up where this stopped:\n  {self.resume_command()}")
        return STOPPED

    def resume_command(self, *extra: str) -> str:
        browser = ["--browser", self.browser] if self.browser else []
        kept = ["--past-limit-warning"] if self.past_limit_warning else []
        return _command("run", self.folder, "--billing", self.billing, "--frames", self.frames, *browser, *kept, *extra)

    # Choosing: walk each group's candidates until enough of them have captions.

    def choose(self, pool: ThreadPoolExecutor) -> list[Ready]:
        if self.plan.mode == "compare":
            candidates = {"strong": self.plan.strong, "weak": self.plan.weak}
            groups = {name: self.fill(pool, videos) for name, videos in candidates.items()}
            if min(map(len, groups.values())) < SMALLEST_GROUP:
                self.handle_shortage(candidates, groups)
            index.set_groups(self.conn, {video.id: name for name, videos in groups.items() for video in videos})
            strong, weak = groups["strong"], groups["weak"]
            # Alternate, so a run that stops early stays balanced.
            return [video for pair in zip(strong, weak) for video in pair] + strong[len(weak):] + weak[len(strong):]
        recent = self.fill(pool, self.plan.recent)
        if not recent and self.trouble:
            raise Stop(f"none of the videos could be read. The last reason was: {list(self.trouble.values())[-1]}")
        if not recent:
            raise Stop("none of this channel's videos could be used. They need captions in the video's own language.")
        index.set_groups(self.conn, {video.id: "recent" for video in recent})
        return recent

    def handle_shortage(self, candidates: dict[str, list[str]], groups: dict[str, list[Ready]]) -> None:
        """Too few videos to compare. If failures explain it, stop. If captions do, ask about habits instead."""
        if all(len(groups[name]) + len(self.trouble.keys() & set(videos)) >= SMALLEST_GROUP
               for name, videos in candidates.items()):
            raise Stop(f"{len(self.trouble)} videos couldn't be read, which leaves too few to compare. "
                       f"The last reason was: {list(self.trouble.values())[-1]}")
        self.plan = Plan("habits", LARGEST_GROUP, [], [], self.plan.recent)
        index.save_scan(self.conn, self.channel, self.plan)
        fewest, most = _requests_left(self.conn, self.folder, self.plan)
        raise Pause("too few of these videos have captions to compare strong with weak. I can look at up to "
                    f"{LARGEST_GROUP} recent videos instead, which describes habits, not what works. That takes {fewest} "
                    f"to {most} Claude requests. Nothing was billed. To go ahead:\n  {self.resume_command()}")

    def fill(self, pool: ThreadPoolExecutor, candidates: list[str]) -> list[Ready]:
        """Return up to the target number of videos with captions, trying earlier failures last."""
        silent = index.ids_in_state(self.conn, "no_captions")
        failed_before = index.ids_in_state(self.conn, "failed") | index.ids_in_state(self.conn, "unavailable")
        left = [v for v in candidates if v not in silent | failed_before]
        left += [v for v in candidates if v in failed_before]
        ready: list[Ready] = []
        while left and len(ready) < self.plan.target:
            size = min(AT_ONCE, self.plan.target - len(ready))
            batch, left = left[:size], left[size:]
            lookups = []
            for video_id in batch:
                known = self.already_labeled(video_id)
                lookups.append((video_id, known, None if known else pool.submit(self.prepare, video_id)))
            for video_id, known, lookup in lookups:
                if known:
                    ready.append(known)
                    continue
                try:
                    state, lines = lookup.result()
                except Exception as problem:
                    self.failed(video_id, problem)
                    continue
                self.failures = 0
                index.set_state(self.conn, video_id, state)
                if state == "fetched":
                    ready.append(Ready(video_id, self.titles[video_id], lines))
            if self.stop_requested:
                raise Stop("you stopped it")
        return ready

    def already_labeled(self, video_id: str) -> Ready | None:
        """Recognize a labeled video from what's on disk, without asking YouTube again."""
        title = self.titles[video_id]
        lines = saved_label(self.conn, self.folder, video_id, title, self.checklist)
        if lines is None:
            return None
        finished = self.frames == "preview" or video_id in index.ids_with_cut_counts(self.conn)
        return Ready(video_id, title, lines, has_label=True, finished=finished)

    def prepare(self, video_id: str) -> tuple[str, list[Line]]:
        folder = self.folder / "videos" / video_id
        info = fetch_info(video_id, folder, self.browser)
        # The listing rounds dates, so check again with the exact one.
        posted = info.get("upload_date")
        if posted and datetime.now() - datetime.strptime(posted, "%Y%m%d") < timedelta(days=YOUNGEST_DAYS):
            return "too_new", []
        captions = fetch_captions(info, folder, self.browser)
        lines = parse_vtt(captions.read_text(encoding="utf-8")) if captions else []
        return ("fetched" if lines else "no_captions"), lines

    # Working: three videos at a time, saving each one as it finishes.

    def work_through(self, pool: ThreadPoolExecutor, videos: list[Ready]) -> None:
        """Stop starting videos at the first reason to, but always save the ones in progress."""
        waiting = list(videos)
        running: dict[Future, Ready] = {}
        reason: Exception | None = None
        while running or (waiting and not reason):
            if self.stop_requested and not reason:
                reason = Stop("you stopped it")
                if running:
                    say("Stopping. Saving the videos in progress first, which can take a few minutes.")
            while waiting and not reason and len(running) < self.room(waiting, running):
                video = waiting.pop(0)
                running[pool.submit(self.watch_and_label, video)] = video
            for future in wait(running, timeout=0.5, return_when=FIRST_COMPLETED).done:
                try:
                    self.record(running.pop(future), future, len(waiting))
                except (Stop, Pause, AccountError) as problem:
                    reason = reason or problem
        if reason:
            raise reason

    def room(self, waiting: list[Ready], running: dict[Future, Ready]) -> int:
        """Go one at a time until Claude has said how much of the plan's limit is used."""
        asking = any(not video.has_label for video in (*waiting, *running.values()))
        return 1 if asking and not self.heard_from_claude else AT_ONCE

    def label_those_without_copies(self, pool: ThreadPoolExecutor) -> None:
        """Label the odd video whose copy failed from preview images, unless every copy failed."""
        if self.without_copy and not index.ids_with_cut_counts(self.conn):
            raise Stop(self.copies_blocked(f"none of the {len(self.without_copy)} video copies"))
        self.work_through(pool, [video._replace(images_only=True) for video in self.without_copy])

    def copies_blocked(self, which: str) -> str:
        return (f"{which} could be used. The last reason was: {self.last_copy_problem}\nThose videos weren't billed. "
                "You can try again later, or use --frames preview to go on without cut counts.")

    def watch_and_label(self, video: Ready) -> Result:
        folder = self.folder / "videos" / video.id
        info = fetch_info(video.id, folder, self.browser)
        watched = watch(info, folder, "preview" if video.images_only else self.frames, self.browser)
        if video.has_label or watched.copy_problem:
            return Result(info, watched)
        answers, reply = label(video.title, next(folder.glob("thumbnail.*")), watched.sheets, video.lines,
                               info["duration"], self.checklist, self.billing, self.repeats)
        return Result(info, watched, answers, reply)

    def record(self, video: Ready, future: Future, left: int) -> None:
        """Save one video's result."""
        try:
            done: Result = future.result()
        except AccountError:
            raise
        except Exception as problem:
            self.failed(video.id, problem)
            return
        self.failures = 0
        if done.watched.copy_problem:
            self.copy_failed(video, done.watched.copy_problem)
            return
        self.copy_failures = 0
        speed = words_per_minute(video.lines, done.info["duration"])
        index.save_measurements(self.conn, video.id, done.info, done.watched, speed)
        if done.reply:
            made_from = input_hash(self.checklist, video.title, video.lines, done.watched.source)
            index.save_label(self.conn, video.id, made_from, done.reply.model, done.answers)
        index.set_state(self.conn, video.id, "labeled")
        self.finished += 1
        say(f"[{self.finished}/{self.total}] {video.title}")
        if done.reply and not self.heard_from_claude:
            self.heard_from_claude = True
            used = done.reply.limit_used or 0
            if used > LIMIT_WARNING and left and not self.past_limit_warning:
                raise Pause(f"{used:.0%} of your plan's limit is used, and {left} videos are left. To continue anyway:\n"
                            f"  {self.resume_command('--past-limit-warning')}")

    def copy_failed(self, video: Ready, reason: str) -> None:
        """Put the video aside unbilled. One failed copy is bad luck; three in a row look like a block."""
        say(f"No video copy for {video.title}: {reason}")
        self.last_copy_problem = reason
        if not video.has_label:
            self.without_copy.append(video)
        self.copy_failures += 1
        if self.copy_failures >= FAILURES_IN_A_ROW:
            raise Stop(self.copies_blocked(f"none of the last {FAILURES_IN_A_ROW} video copies"))

    def failed(self, video_id: str, problem: Exception) -> None:
        known = isinstance(problem, (FetchError, RequestError, subprocess.SubprocessError))
        reason = str(problem) if known else f"{type(problem).__name__}: {problem}"
        only_this_one = isinstance(problem, FetchError) and ONE_VIDEO.search(reason) and not EVERY_VIDEO.search(reason)
        index.set_state(self.conn, video_id, "unavailable" if only_this_one else "failed", reason)
        say(f"Skipped {self.titles[video_id]}: {reason}")
        if only_this_one:
            return
        self.trouble[video_id] = reason
        self.failures += 1
        if self.failures >= FAILURES_IN_A_ROW:
            raise Stop(f"{FAILURES_IN_A_ROW} videos in a row failed. The last reason was: {reason}")


def describe(conn: sqlite3.Connection) -> str:
    """Put the summary into words."""
    found = index.summary(conn)
    states, groups = found["states"], found["groups"]
    counts = [f"{states.get('labeled', 0)} labeled"]
    counts += [f"{states[state]} {words}" for state, words in
               (("fetched", "waiting"), ("no_captions", "without captions"), ("too_new", "too new"),
                ("unavailable", "unavailable"), ("failed", "failed"))
               if states.get(state)]
    lines = [f"Videos: {', '.join(counts)}"]
    if groups:
        lines.append("Groups: " + ", ".join(f"{count} {group}" for group, count in sorted(groups.items())))
    if found["views"] is not None:
        lines.append(f"Typical video: {found['views']:,.0f} views")
    if found["shots_per_minute"] is not None:
        lines.append(f"Editing: {found['shots_per_minute']:g} shots a minute")
    if found["words_per_minute"] is not None:
        lines.append(f"Speech: {found['words_per_minute']:g} words a minute")
    if found["preview_only"]:
        lines.append(f"Preview images only: {found['preview_only']} without cut counts")
    lines += [f"Not used: {title}: {reason}" for title, reason in found["failures"]]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
