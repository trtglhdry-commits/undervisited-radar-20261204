"""Undervisited Radar: rank the Roblox games most likely to break out.

Reads one snapshot JSON from /input/<id>.in and writes {"ranked": [...]}
to /output/<id>.out.  A game is eligible when visits < 25,000; it breaks
out when visits + next-30-days visits >= 100,000.

Method (fitted on the 12 public practice snapshots):
  * For each eligible game, estimate its sustained daily growth with a
    log-linear regression over its nonzero daily_visits, shrunk when only
    a few nonzero days exist (new launches).  Project the next 30 days
    exponentially from the last-3-day level, with the daily growth rate
    capped at 12%.
  * Penalise one-day spikes (max >> median of the last 7 days), fading
    tails (last day far below the recent max) and uneven last-3 days.
  * Weight by staying power: favorites/visits and avg_session_min.
  * Discount old games (age > 40 days) mildly.
  * Infer the week type from the platform itself: the median log-slope
    of the established (ineligible) games.  Viral weeks drift up
    (~+0.026/day), normal weeks are flat (~0), quiet weeks drift down
    (~-0.01) and dead weeks drift down hard (~-0.023).  The number of
    picks follows the expected breakout count: 10 viral, 6 normal,
    3 quiet, and an empty list for a dead week (an empty list is the
    only passing answer when nothing breaks out, and any pick scores 0).
Deterministic: no randomness, no clock, ties broken by game id.
Stdlib only, no network.
"""

import json
import math
import os
import sys

ELIGIBLE_MAX = 25000
BREAKOUT_TARGET = 100000
MAX_PICKS = 10
GROWTH_CAP = 0.12
SHRINK = 3.0


def _log_slope(days):
    """Log-linear slope per day over the nonzero entries of `days`.

    `days` is a list of (index, value) with value > 0.  Returns 0.0 when
    fewer than two points exist.
    """
    n = len(days)
    if n < 2:
        return 0.0
    mx = sum(p[0] for p in days) / n
    my = sum(math.log(p[1]) for p in days) / n
    den = sum((p[0] - mx) ** 2 for p in days)
    if den <= 0.0:
        return 0.0
    return sum((p[0] - mx) * (math.log(p[1]) - my) for p in days) / den


def _median(values):
    vals = sorted(values)
    m = len(vals)
    if m == 0:
        return 0.0
    if m % 2:
        return float(vals[m // 2])
    return (vals[m // 2 - 1] + vals[m // 2]) / 2.0


def _game_features(game):
    d = game.get("daily_visits") or []
    d = [int(x) if x is not None else 0 for x in d]
    n = len(d)
    if n == 0:
        d = [0]
        n = 1
    last3 = d[-3:]
    last7 = d[-7:]
    first7 = d[:7]
    l3 = sum(last3) / float(len(last3))
    med3 = _median(last3)
    med7 = _median(last7)
    nz = [(j, x) for j, x in enumerate(d) if x > 0]
    slope = _log_slope(nz)
    prev3 = d[-6:-3] if n >= 6 else last7
    prev_med = _median(prev3)
    mom = math.log(max(med3, 1.0)) - math.log(max(prev_med, 1.0))
    spike = max(last7) / max(med7, 1.0)
    decay = d[-1] / float(max(max(last7), 1))
    visits = game.get("visits") or 0
    try:
        visits = int(visits)
    except (TypeError, ValueError):
        visits = 0
    fav = game.get("favorites") or 0
    try:
        fav = float(fav) / max(visits, 1)
    except (TypeError, ValueError):
        fav = 0.0
    sess = game.get("avg_session_min") or 0.0
    try:
        sess = float(sess)
    except (TypeError, ValueError):
        sess = 0.0
    age = game.get("days_since_release") or 1
    try:
        age = int(age)
    except (TypeError, ValueError):
        age = 1
    return {
        "l3": l3,
        "med3": med3,
        "slope": slope,
        "mom": mom,
        "spike": spike,
        "decay": decay,
        "fav": fav,
        "sess": sess,
        "visits": visits,
        "age": age,
        "nz": len(nz),
    }


def _quality(feat):
    q = 0.75 + 0.5 * min(max(feat["fav"], 0.0), 0.15) / 0.15
    q *= 0.85 + 0.3 * min(max(feat["sess"], 0.0), 30.0) / 30.0
    return q


def _projected_total(feat):
    """Projected visits after 30 days (current visits + projected gain)."""
    base = feat["l3"]
    if base <= 0.0:
        return float(feat["visits"])
    slope = feat["slope"]
    if feat["nz"] < 14:
        slope = slope * feat["nz"] / (feat["nz"] + SHRINK)
    rate = 0.7 * slope + 0.3 * max(min(feat["mom"] / 3.0, 0.3), -0.2)
    rate = min(max(rate, -0.05), GROWTH_CAP)
    if rate <= 0.001:
        gain = base * 30.0
    else:
        gain = base * ((1.0 + rate) * ((1.0 + rate) ** 30 - 1.0) / rate)
    spike = min(feat["spike"], 6.0)
    gain /= 1.0 + 0.8 * max(spike - 1.8, 0.0)
    if feat["decay"] < 0.6:
        gain *= 0.5 + 0.5 * feat["decay"]
    if feat["med3"] < 0.5 * base:
        gain *= 0.6
    gain *= _quality(feat)
    if feat["age"] > 40:
        gain *= math.exp(-(feat["age"] - 40) / 80.0)
    return float(feat["visits"]) + gain


def _platform_slope(games):
    """Median log-slope of the established (ineligible) games.

    This is the platform drift for the week: viral ~+0.026, normal ~0,
    quiet ~-0.01, dead ~-0.023 on the public snapshots.
    """
    slopes = []
    for game in games:
        visits = game.get("visits") or 0
        try:
            visits = int(visits)
        except (TypeError, ValueError):
            continue
        if visits < ELIGIBLE_MAX:
            continue
        d = game.get("daily_visits") or []
        nz = [(j, x) for j, x in enumerate(d) if x and x > 0]
        slopes.append(_log_slope(nz))
    if not slopes:
        # No established games: fall back to all games.
        for game in games:
            d = game.get("daily_visits") or []
            nz = [(j, x) for j, x in enumerate(d) if x and x > 0]
            slopes.append(_log_slope(nz))
    if not slopes:
        return 0.0
    return _median(slopes)


def rank_games(snapshot):
    games = snapshot.get("games") or []
    if not games:
        return []
    drift = _platform_slope(games)
    if drift > 0.015:
        picks = 10
    elif drift > -0.002:
        picks = 6
    elif drift > -0.017:
        picks = 3
    else:
        return []
    scored = []
    for game in games:
        visits = game.get("visits") or 0
        try:
            visits = int(visits)
        except (TypeError, ValueError):
            continue
        if visits >= ELIGIBLE_MAX:
            continue
        gid = game.get("id")
        if not isinstance(gid, str) or not gid:
            continue
        feat = _game_features(game)
        total = _projected_total(feat)
        # A pick must at least project to the breakout line; a game whose
        # own projection cannot reach 100k visits is not a credible pick
        # (this also keeps degenerate all-flat snapshots empty).
        if total < BREAKOUT_TARGET:
            continue
        scored.append((total, gid))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for _, gid in scored[:picks]]


def solve_file(in_path, out_path):
    with open(in_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    ranked = rank_games(snapshot)
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"ranked": ranked}))


def main(argv):
    if len(argv) >= 3:
        solve_file(argv[1], argv[2])
        return 0
    in_dir = "/input"
    out_dir = "/output"
    if os.path.isdir(in_dir):
        names = sorted(fn for fn in os.listdir(in_dir) if fn.endswith(".in"))
        if not names:
            return 0
        os.makedirs(out_dir, exist_ok=True)
        for name in names:
            stem = name[:-3]
            solve_file(os.path.join(in_dir, name),
                       os.path.join(out_dir, stem + ".out"))
        return 0
    # Fallback for local runs: stdin in, stdout out.
    data = sys.stdin.read()
    if not data.strip():
        return 0
    snapshot = json.loads(data)
    sys.stdout.write(json.dumps({"ranked": rank_games(snapshot)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
