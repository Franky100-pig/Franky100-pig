#!/usr/bin/env python3
"""Render the profile's activity card (the four numbers only) as SVG.

One script, no dependencies: it calls GitHub's GraphQL API for the last 365 days,
works out the four numbers, and writes activity-<theme>.svg for each theme in
THEMES. Deterministic: no timestamp in the output, so a rerun with unchanged
data produces a byte-identical file and the workflow makes no commit.

Usage:
    GITHUB_TOKEN=... python3 scripts/activity_card.py [USER] [OUTDIR]

USER defaults to the repo owner (github.repository_owner in Actions), OUTDIR to
the repo root. In Actions the token is passed in from the workflow; locally any
token that can read public contribution data works (gh auth token is enough).
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch(token: str, login: str, start: date, end: date) -> dict:
    """The contribution calendar for the inclusive UTC date window [start, end]."""
    body = json.dumps(
        {
            "query": QUERY,
            "variables": {
                "login": login,
                "from": datetime(start.year, start.month, start.day, tzinfo=timezone.utc).isoformat(),
                "to": datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc).isoformat(),
            },
        }
    ).encode()
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-activity-card",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    if payload.get("errors"):
        raise RuntimeError("GraphQL: " + "; ".join(e["message"] for e in payload["errors"]))
    user = payload["data"]["user"]
    if user is None:
        raise RuntimeError(f"GitHub user {login!r} not found")
    return user["contributionsCollection"]["contributionCalendar"]


def stats(calendar: dict, end: date) -> dict:
    """Total, current and longest streaks, and active days, over the 365 days to `end`.

    GitHub's own rules: a UTC day is active when it has at least one contribution;
    a streak is a run of active days; the current streak still counts yesterday's
    run when today has no contributions yet (the day isn't over).
    """
    days = [
        (date.fromisoformat(d["date"]), d["contributionCount"])
        for week in calendar["weeks"]
        for d in week["contributionDays"]
        if date.fromisoformat(d["date"]) <= end
    ]
    days.sort()
    # The API can return a few days before the requested window (the first week
    # starts on a Sunday); keep only the last 365 dates.
    days = days[-365:]
    counts = [count for _, count in days]
    total = sum(counts)

    active_flags = [count > 0 for count in counts]
    active = sum(active_flags)

    longest = run = 0
    for flag in active_flags:
        run = run + 1 if flag else 0
        longest = max(longest, run)

    current = 0
    i = len(active_flags) - 1
    if i >= 0 and not active_flags[i]:  # today still open: start from yesterday
        i -= 1
    while i >= 0 and active_flags[i]:
        current += 1
        i -= 1

    return {"total": total, "current": current, "longest": longest, "active": active}


# Palettes. The screenshot's four tiles are the only thing kept; the monthly
# grid below is left to GitHub's native contribution graph on the profile.
THEMES = {
    "green": {
        "bg": "#0a1120",
        "panel": "#0e1729",
        "line": "#1f2c45",
        "label": "#8a9ab5",
        "number": "#eaf0fa",
        "accent": "#4ade80",
        "corner": "#4ade80",
    },
    "orange": {
        "bg": "#140f0a",
        "panel": "#1c150e",
        "line": "#3a2a18",
        "label": "#b29a7c",
        "number": "#f8efe2",
        "accent": "#fb923c",
        "corner": "#fb923c",
    },
}

WIDTH, HEIGHT = 1080, 210
FONT = "'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace"


def esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render(values: dict, name: str, colors: dict) -> str:
    """The card: corner marks, the '05 / ACTIVITY' header, and four stat tiles."""
    tiles = [
        (f"{values['total']:,}", "CONTRIBUTIONS"),
        (f"{values['current']} d", "CURRENT STREAK"),
        (f"{values['longest']} d", "LONGEST STREAK"),
        (f"{values['active']}", "ACTIVE DAYS"),
    ]
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        f'aria-label="{values["total"]:,} contributions, {values["current"]} day current streak, '
        f'{values["longest"]} day longest streak, {values["active"]} active days in the last 365 days">',
        f"<rect width=\"{WIDTH}\" height=\"{HEIGHT}\" fill=\"{colors['bg']}\"/>",
        f"<rect x=\"0.5\" y=\"0.5\" width=\"{WIDTH - 1}\" height=\"{HEIGHT - 1}\" "
        f"fill=\"none\" stroke=\"{colors['line']}\"/>",
        # The four corner marks, as in the screenshot.
    ]
    for x, sign_x in ((14, 1), (WIDTH - 14, -1)):
        for y, sign_y in ((14, 1), (HEIGHT - 14, -1)):
            out.append(
                f'<path d="M{x} {y + sign_y * 12} V{y} H{x + sign_x * 12}" fill="none" '
                f"stroke=\"{colors['corner']}\" stroke-width=\"1.5\"/>"
            )

    # Header row: small number box + section title, and the window on the right.
    out.append(
        f'<rect x="34" y="20" width="26" height="20" fill="none" stroke="{colors["line"]}"/>'
        f'<text x="47" y="35" fill="{colors["accent"]}" font-family="{FONT}" font-size="13" '
        f'text-anchor="middle">05</text>'
        f'<text x="72" y="35" fill="{colors["number"]}" font-family="{FONT}" font-size="14" '
        f'letter-spacing="4">ACTIVITY</text>'
        f'<text x="{WIDTH - 36}" y="35" fill="{colors["label"]}" font-family="{FONT}" font-size="12" '
        f'letter-spacing="2" text-anchor="end">LAST 365 DAYS</text>'
        f'<line x1="34" y1="52" x2="{WIDTH - 34}" y2="52" stroke="{colors["line"]}"/>'
    )

    # Four tiles, equally spaced with a 14 px gutter.
    gutter, margin = 14, 34
    tile_w = (WIDTH - 2 * margin - 3 * gutter) / 4
    tile_y, tile_h = 66, 118
    for index, (number, label) in enumerate(tiles):
        x = margin + index * (tile_w + gutter)
        out.append(
            f'<rect x="{x:.1f}" y="{tile_y}" width="{tile_w:.1f}" height="{tile_h}" '
            f'fill="{colors["panel"]}" stroke="{colors["line"]}"/>'
            f'<text x="{x + 20:.1f}" y="{tile_y + 60}" fill="{colors["number"]}" '
            f'font-family="{FONT}" font-size="38" font-weight="700">{esc(number)}</text>'
            f'<text x="{x + 20:.1f}" y="{tile_y + 94}" fill="{colors["label"]}" '
            f'font-family="{FONT}" font-size="12" letter-spacing="2">{label}</text>'
        )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    login = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GITHUB_REPOSITORY_OWNER", "Franky100-pig")
    outdir = Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        raise SystemExit("GITHUB_TOKEN (or GH_TOKEN) must be set")

    today = datetime.now(timezone.utc).date()
    calendar = fetch(token, login, today - timedelta(days=364), today)
    values = stats(calendar, today)
    outdir.mkdir(parents=True, exist_ok=True)
    for name, colors in THEMES.items():
        path = outdir / f"activity-{name}.svg"
        path.write_text(render(values, name, colors), encoding="utf-8")
        print(f"{path}: {values['total']:,} / {values['current']}d / {values['longest']}d / {values['active']}")


if __name__ == "__main__":
    main()
