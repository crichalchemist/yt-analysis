"""Pick strong and weak videos by comparing each one with its neighbors."""

from __future__ import annotations

from statistics import median
from typing import NamedTuple

NEWEST_CONSIDERED = 200
YOUNGEST_DAYS = 30
NEIGHBORS = 20
SMALLEST_COMPARISON = 40
LARGEST_GROUP = 30
MOST_REPEATS = 10


class Listed(NamedTuple):
    id: str
    title: str
    position: int  # 0 is the newest upload
    views: int | None
    age_days: int | None
    duration: float | None


class Plan(NamedTuple):
    mode: str  # "compare", or "habits" when there are too few videos to compare
    target: int  # videos to label per group
    strong: list[str]  # candidates in the order to try, with spares beyond the target
    weak: list[str]
    recent: list[str]


def eligible(videos: list[Listed]) -> list[Listed]:
    usable = [
        v for v in sorted(videos, key=lambda v: v.position)
        if v.views is not None and v.age_days is not None and v.age_days >= YOUNGEST_DAYS
    ]
    return usable[:NEWEST_CONSIDERED]


def score(videos: list[Listed]) -> dict[str, float]:
    """Views divided by what was normal for the videos posted around it."""
    ordered = sorted(videos, key=lambda v: v.position)
    scores = {}
    for i, video in enumerate(ordered):
        others = [j for j in range(len(ordered)) if j != i]
        nearest = sorted(others, key=lambda j: abs(j - i))[:NEIGHBORS]
        normal = median([ordered[j].views for j in nearest]) if nearest else 0
        scores[video.id] = video.views / max(1, normal)
    return scores


def make_plan(videos: list[Listed]) -> Plan:
    usable = eligible(videos)
    recent = [v.id for v in usable]
    if len(usable) < SMALLEST_COMPARISON:
        return Plan("habits", LARGEST_GROUP, [], [], recent)
    scores = score(usable)
    best_first = sorted(recent, key=lambda video_id: scores[video_id], reverse=True)
    candidates = len(usable) // 3
    return Plan(
        "compare",
        min(LARGEST_GROUP, len(usable) // 4),
        best_first[:candidates],
        best_first[::-1][:candidates],
        recent,
    )


def request_range(plan: Plan, already_labeled: int) -> tuple[int, int]:
    """Fewest and most labeling requests a run can still make."""
    total = 2 * plan.target if plan.mode == "compare" else min(plan.target, len(plan.recent))
    left = max(0, total - already_labeled)
    return (left, left + MOST_REPEATS) if left else (0, 0)
