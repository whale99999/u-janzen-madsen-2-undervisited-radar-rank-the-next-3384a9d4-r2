#!/usr/bin/env python3
"""Undervisited Radar: rank small Roblox games most likely to break out.

For each snapshot we combine two views of a game's recent daily visits:

* a logistic model over damped 30-day projections of a log-linear trend
  fitted to the game's daily series, plus engagement features, and
* a robust projection that first Winsorizes the daily series (so a single
  freak spike cannot dominate), then lets strong favourite / session
  signals stretch the trend a little before projecting 30 days out.

The two rankings are merged by rank sum, a platform-wide drift gate
suppresses picks when the whole catalogue is cooling, and a projection
floor keeps only games with a plausible path to a breakout.
"""

import json
import math
import os
import statistics
import sys

MU = [9.120194456151886, 9.227727886055943, 2.882637871047852,
      0.14268488142006847, 0.052467210006016916, 13.898709677419369,
      3.6516849955654798, 0.01598563820026616]
SD = [1.337848026110343, 1.5070570034729047, 2.564792180020115,
      0.17875909470336152, 0.02984697592663667, 7.748135708201991,
      1.480906496544965, 0.10017538214710006]
W = [0.8222482765430242, 0.5497543540656348, -0.8104910810278938,
     0.7100725530347232, 0.43506423492479307, 0.09693727914790612,
     -0.25139677257353926, 0.08516156619911605]
B = -4.510716795265547

MAX_VISITS = 25000
MAX_PICKS = 10
HORIZON = 30


def trend_fit(series):
    """OLS fit of log1p(value) on day index over the active window.

    The active window starts at the first nonzero day.  Returns
    (level, slope) where level is the fitted value, mapped back out of
    log space, at the last day index.
    """
    if not series:
        return 0.0, 0.0
    start = None
    for i, v in enumerate(series):
        if v != 0:
            start = i
            break
    if start is None:
        return float(series[-1]), 0.0
    xs = list(range(start, len(series)))
    if len(xs) < 2:
        return float(series[-1]), 0.0
    ys = [math.log1p(float(series[i])) for i in xs]
    n = len(xs)
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return float(series[-1]), 0.0
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    fitted_last = intercept + slope * xs[-1]
    level = math.exp(fitted_last) - 1.0
    if level < 0.0:
        level = 0.0
    return level, slope


def project(visits, level, slope, damp):
    """Roll the fitted daily level forward 30 days with a damped slope."""
    total = float(visits)
    cur = float(level)
    s = float(slope)
    for _ in range(HORIZON):
        cur *= math.exp(s)
        total += cur
        s *= damp
    return total


def platform_drift(games):
    """Ratio of second-half to first-half daily visits across all games."""
    first = 0.0
    second = 0.0
    for g in games:
        daily = g.get("daily_visits") or []
        half = len(daily) // 2
        first += sum(daily[:half])
        second += sum(daily[half:])
    if first == 0:
        return 0.0 if second == 0 else float("inf")
    return second / first


def logistic_probability(game, level, slope):
    """Breakout probability from the standardised logistic model."""
    daily = game.get("daily_visits") or []
    visits = game.get("visits", 0) or 0
    favorites = game.get("favorites", 0) or 0
    sess = game.get("avg_session_min", 0) or 0
    fav = (favorites / visits) if visits else 0.0
    total_daily = sum(daily)
    if daily and total_daily:
        mean_daily = total_daily / len(daily)
        spike = max(daily) / mean_daily if mean_daily else 0.0
        last_share = daily[-1] / total_daily
    else:
        spike = 0.0
        last_share = 0.0
    p85 = project(visits, level, slope, 0.85)
    p93 = project(visits, level, slope, 0.93)
    feats = [
        math.log1p(max(p85, 0.0)),
        math.log1p(max(p93, 0.0)),
        spike,
        last_share,
        fav,
        float(sess),
        math.log1p(game.get("days_since_release", 0) or 0),
        slope,
    ]
    z = B
    for x, mu, sd, w in zip(feats, MU, SD, W):
        z += w * ((x - mu) / sd)
    # Guard against overflow in exp for extreme z.
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    ez = math.exp(z)
    return ez / (1.0 + ez)


def winsorize(series):
    """Cap every day at Q3 + 3 * IQR of the active (nonzero) values."""
    active = [float(v) for v in series if v != 0]
    if len(active) < 4:
        return [float(v) for v in series]
    q1, _q2, q3 = statistics.quantiles(active, n=4)
    cap = q3 + 3.0 * (q3 - q1)
    return [min(float(v), cap) for v in series]


def robust_projection(game):
    """30-day projection from the Winsorized trend, stretched by 'stay'."""
    daily = game.get("daily_visits") or []
    visits = game.get("visits", 0) or 0
    favorites = game.get("favorites", 0) or 0
    sess = game.get("avg_session_min", 0) or 0
    fav = (favorites / visits) if visits else 0.0
    level, slope = trend_fit(winsorize(daily))
    stay = 1.0 + 0.35 * (fav * 10.0 + sess / 20.0 - 0.8)
    return project(visits, level, slope * stay, 0.88)


def rank_snapshot(snapshot):
    games = snapshot.get("games") or []
    drift = platform_drift(games)
    if drift < 1.07:
        return []

    scored = []  # (snapshot index, id, robust projection, probability)
    for idx, g in enumerate(games):
        visits = g.get("visits", 0) or 0
        if visits >= MAX_VISITS:
            continue
        daily = g.get("daily_visits") or []
        level, slope = trend_fit(daily)
        prob = logistic_probability(g, level, slope)
        robust = robust_projection(g)
        scored.append([idx, g.get("id"), robust, prob])

    # 0-based ranks under each view, stable in snapshot order.
    by_robust = sorted(range(len(scored)), key=lambda i: -scored[i][2])
    by_prob = sorted(range(len(scored)), key=lambda i: -scored[i][3])
    rank_a = [0] * len(scored)
    rank_b = [0] * len(scored)
    for pos, i in enumerate(by_robust):
        rank_a[i] = pos
    for pos, i in enumerate(by_prob):
        rank_b[i] = pos
    for i, row in enumerate(scored):
        row.append(rank_a[i] + rank_b[i])

    order = sorted(range(len(scored)), key=lambda i: scored[i][4])
    # When the whole platform is only drifting up weakly, demand a much
    # stronger individual projection before spending a pick on a game.
    floor = 75000 if drift < 1.15 else 45000
    picks = []
    for i in order:
        if scored[i][2] >= floor:
            picks.append(scored[i][1])
        if len(picks) >= MAX_PICKS:
            break
    return picks


def main(argv):
    input_dir = argv[1] if len(argv) > 1 else "/input"
    output_dir = argv[2] if len(argv) > 2 else "/output"
    os.makedirs(output_dir, exist_ok=True)
    for name in sorted(os.listdir(input_dir)):
        if not name.endswith(".in"):
            continue
        with open(os.path.join(input_dir, name), "r", encoding="utf-8") as fh:
            snapshot = json.load(fh)
        picks = rank_snapshot(snapshot)
        out_name = name[:-len(".in")] + ".out"
        with open(os.path.join(output_dir, out_name), "w", encoding="utf-8") as fh:
            json.dump({"ranked": picks}, fh)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
