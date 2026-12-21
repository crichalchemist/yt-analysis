"""Scan a YouTube channel, then watch and label its strong and weak videos.

    python3 main.py check                 are the tools ready, and who would be billed?
    python3 main.py scan @channel         choose videos; bills nothing
    python3 main.py run FOLDER ...        watch and label them; safe to stop and run again
    python3 main.py status FOLDER         what's done so far
"""

from __future__ import annotations

import argparse
import json
import shlex
import signal
import sqlite3
import subprocess
import sys
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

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


class Stop(Exception):
    """Something no other video would survive. The message is the reason."""


class Ready(NamedTuple):
    """A chosen video whose captions are saved."""

    id: str
    title: str
    lines: list[Line]
    labeled: bool


class Labeled(NamedTuple):
    info: dict
    watched: Watched
    input_hash: str
    answers: dict | None  # None when an earlier label still fits
    reply: Reply | None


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
        print(problem)
        return STOPPED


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
    fewest, most = request_range(plan, _labeled_already(conn, plan))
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


def _labeled_already(conn: sqlite3.Connection, plan: Plan) -> int:
    done = index.labeled_ids(conn)
    groups = [plan.strong, plan.weak] if plan.mode == "compare" else [plan.recent]
    return sum(min(plan.target, len(done.intersection(group))) for group in groups)


class Run:
    """One run over a scanned channel. Only this thread touches the database."""

    def __init__(self, conn: sqlite3.Connection, args: argparse.Namespace) -> None:
        self.conn = conn
        self.folder: Path = args.folder
        self.billing: str = args.billing
        self.frames: str = args.frames
        self.browser: str | None = args.browser
        self.past_limit_warning: bool = args.past_limit_warning
        self.channel, self.plan = index.load_scan(conn)
        self.titles = {video.id: video.title for video in self.channel.videos}
        self.checklist = load_checklist()
        self.repeats = RepeatBudget(MOST_REPEATS)
        self.failures = 0
        self.finished = 0
        self.total = 0

    def go(self) -> int:
        choices = check.accounts()
        if self.billing not in [account["billing"] for account in choices]:
            missing = "ANTHROPIC_API_KEY isn't set" if self.billing == "api-key" else "Claude Code isn't signed in to a plan"
            raise Stop(f"Can't bill {self.billing}: {missing}. Nothing was billed.")
        for stop_signal in (signal.SIGINT, signal.SIGTERM):
            signal.signal(stop_signal, _treat_as_ctrl_c)
        delete_copies(self.folder)
        with ThreadPoolExecutor(AT_ONCE) as pool:
            try:
                chosen = self.choose(pool)
                waiting = [video for video in chosen if not video.labeled]
                self.finished, self.total = len(chosen) - len(waiting), len(chosen)
                if waiting:
                    limit_used = self.label_all(pool, waiting[:1])
                    if limit_used and limit_used > LIMIT_WARNING and waiting[1:] and not self.past_limit_warning:
                        print(f"Paused: {limit_used:.0%} of your plan's limit is used, and {len(waiting) - 1} videos are "
                              f"left. To continue anyway:\n  {self.resume_command('--past-limit-warning')}")
                        return PAUSED
                    self.label_all(pool, waiting[1:])
            except (Stop, AccountError) as problem:
                return self.stopped(str(problem))
            except KeyboardInterrupt:
                return self.stopped("you stopped it")
            finally:
                delete_copies(self.folder)
        print(describe(self.conn))
        return DONE

    def stopped(self, reason: str) -> int:
        print(f"Stopped: {reason}")
        if "not a bot" in reason:
            print("YouTube is asking for a sign-in. Waiting an hour often clears it. You can also add --browser NAME, "
                  "which lets yt-dlp read that browser's YouTube cookies.")
        print(f"Finished labels are saved. To pick up where this stopped:\n  {self.resume_command()}")
        return STOPPED

    def resume_command(self, *extra: str) -> str:
        browser = ["--browser", self.browser] if self.browser else []
        kept = ["--past-limit-warning"] if self.past_limit_warning else []
        return _command("run", self.folder, "--billing", self.billing, "--frames", self.frames, *browser, *kept, *extra)

    # Choosing: walk each group's candidates until enough of them have captions.

    def choose(self, pool: ThreadPoolExecutor) -> list[Ready]:
        if self.plan.mode == "compare":
            strong = self.fill(pool, self.plan.strong)
            weak = self.fill(pool, self.plan.weak)
            if min(len(strong), len(weak)) >= SMALLEST_GROUP:
                for group, videos in (("strong", strong), ("weak", weak)):
                    for video in videos:
                        index.set_group(self.conn, video.id, group)
                # Alternate, so a run that stops early stays balanced.
                return [video for pair in zip(strong, weak) for video in pair] + strong[len(weak):] + weak[len(strong):]
            print("Too few of these videos have captions to compare strong with weak. "
                  "Looking at recent videos instead, to describe habits only.")
            self.plan = Plan("habits", LARGEST_GROUP, [], [], self.plan.recent)
            index.save_scan(self.conn, self.channel, self.plan)
        recent = self.fill(pool, self.plan.recent)
        if not recent:
            raise Stop("None of this channel's videos could be read. They need captions in the video's own language.")
        for video in recent:
            index.set_group(self.conn, video.id, "recent")
        return recent

    def fill(self, pool: ThreadPoolExecutor, candidates: list[str]) -> list[Ready]:
        ready: list[Ready] = []
        left = iter(candidates)
        known_silent = index.ids_in_state(self.conn, "no_captions")
        while len(ready) < self.plan.target:
            batch: list[Ready | str] = []
            for video_id in left:
                if video_id not in known_silent:
                    batch.append(self.already_labeled(video_id) or video_id)
                if len(batch) == min(AT_ONCE, self.plan.target - len(ready)):
                    break
            if not batch:
                break
            lookups = [(v, None if isinstance(v, Ready) else pool.submit(self.prepare, v)) for v in batch]
            for video, lookup in lookups:
                if lookup is None:
                    ready.append(video)
                    continue
                try:
                    state, lines = lookup.result()
                except Exception as problem:
                    self.failed(video, problem)
                    continue
                self.failures = 0
                index.set_state(self.conn, video, state)
                if state == "fetched":
                    ready.append(Ready(video, self.titles[video], lines, False))
        return ready

    def already_labeled(self, video_id: str) -> Ready | None:
        """Recognize a finished video from what's on disk, without asking YouTube again."""
        saved = sorted(self.video_folder(video_id).glob("captions.*.vtt"))
        if not saved:
            return None
        lines = parse_vtt(saved[0].read_text(encoding="utf-8"))
        sources = self.labeled_sources(video_id, lines)
        # A label made from preview images is worth redoing if the person now wants cut counts.
        good = "copy" in sources or ("preview" in sources and self.frames == "preview")
        return Ready(video_id, self.titles[video_id], lines, True) if good else None

    def labeled_sources(self, video_id: str, lines: list[Line]) -> set[str]:
        title = self.titles[video_id]
        return {source for source in ("copy", "preview")
                if index.has_label(self.conn, video_id, input_hash(self.checklist, title, lines, source))}

    def video_folder(self, video_id: str) -> Path:
        return self.folder / "videos" / video_id

    def prepare(self, video_id: str) -> tuple[str, list[Line]]:
        folder = self.video_folder(video_id)
        info = fetch_info(video_id, folder, self.browser)
        # The listing rounds dates, so check again with the exact one.
        posted = info.get("upload_date")
        if posted and datetime.now() - datetime.strptime(posted, "%Y%m%d") < timedelta(days=YOUNGEST_DAYS):
            return "too_new", []
        captions = fetch_captions(info, folder, self.browser)
        lines = parse_vtt(captions.read_text(encoding="utf-8")) if captions else []
        return ("fetched" if lines else "no_captions"), lines

    # Labeling: three videos at a time, saving each one as it finishes.

    def label_all(self, pool: ThreadPoolExecutor, videos: list[Ready]) -> float | None:
        """Return how much of the plan's limit is used, as of the last video that said."""
        waiting, limit_used = list(videos), None
        running: dict[Future, Ready] = {}
        try:
            while waiting or running:
                while waiting and len(running) < AT_ONCE:
                    video = waiting.pop(0)
                    running[self.start(pool, video)] = video
                for future in wait(running, return_when=FIRST_COMPLETED).done:
                    limit_used = self.record(running.pop(future), future) or limit_used
        except (Stop, AccountError, KeyboardInterrupt):
            if running:
                print("Stopping. Saving the videos already in progress first.")
            for future, video in running.items():
                try:
                    self.record(video, future)
                except (Stop, AccountError):
                    pass  # the first reason is the one to report
            raise
        return limit_used

    def start(self, pool: ThreadPoolExecutor, video: Ready) -> Future:
        return pool.submit(self.watch_and_label, video, self.labeled_sources(video.id, video.lines))

    def watch_and_label(self, video: Ready, labeled_sources: set[str]) -> Labeled:
        folder = self.video_folder(video.id)
        info = fetch_info(video.id, folder, self.browser)
        watched = watch(info, folder, self.frames, self.browser)
        made_from = input_hash(self.checklist, video.title, video.lines, watched.source)
        if watched.source in labeled_sources:
            return Labeled(info, watched, made_from, None, None)
        thumbnail = next(folder.glob("thumbnail.*"))
        answers, reply = label(video.title, thumbnail, watched.sheets, video.lines, info["duration"],
                               self.checklist, self.billing, self.repeats)
        return Labeled(info, watched, made_from, answers, reply)

    def record(self, video: Ready, future: Future) -> float | None:
        """Save one video's result. Return how much of the plan's limit is used, if Claude said."""
        try:
            done: Labeled = future.result()
        except AccountError:
            raise
        except Exception as problem:
            self.failed(video.id, problem)
            return None
        self.failures = 0
        speed = words_per_minute(video.lines, done.info["duration"])
        index.save_measurements(self.conn, video.id, done.info, done.watched, speed)
        if done.reply:
            index.save_label(self.conn, video.id, done.input_hash, done.reply.model, done.answers)
        index.set_state(self.conn, video.id, "labeled")
        self.finished += 1
        print(f"[{self.finished}/{self.total}] {video.title}", flush=True)
        return done.reply.limit_used if done.reply else None

    def failed(self, video_id: str, problem: Exception) -> None:
        known = isinstance(problem, (FetchError, RequestError, subprocess.SubprocessError))
        reason = str(problem) if known else f"{type(problem).__name__}: {problem}"
        index.set_state(self.conn, video_id, "failed", reason)
        print(f"Skipped {self.titles[video_id]}: {reason}", flush=True)
        self.failures += 1
        if self.failures >= FAILURES_IN_A_ROW:
            raise Stop(f"{FAILURES_IN_A_ROW} videos in a row failed. The last reason was: {reason}")


def _treat_as_ctrl_c(*_: object) -> None:
    raise KeyboardInterrupt


def describe(conn: sqlite3.Connection) -> str:
    """Put the summary into words."""
    found = index.summary(conn)
    states, groups = found["states"], found["groups"]
    counts = [f"{states.get('labeled', 0)} labeled"]
    counts += [f"{states[state]} {words}" for state, words in
               (("fetched", "waiting"), ("no_captions", "without captions"), ("too_new", "too new"), ("failed", "failed"))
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
    lines += [f"Failed: {title}: {reason}" for title, reason in found["failures"]]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
