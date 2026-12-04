# Undervisited Radar

A small, dependency-free forecaster that scans a snapshot of little-visited
Roblox games and ranks the ones most likely to break out over the next
30 days.

Each game under 25,000 visits gets two readings of its daily-visit history:
a log-linear trend projected forward with damped growth, scored by a
logistic model over projection and engagement features, and a robust
projection fitted after Winsorizing the series so one freak spike cannot
fake a breakout, with loyal-player signals (favourites and session length)
allowed to stretch the trend slightly. The two rankings are merged by rank
sum. A platform-wide drift check suppresses all picks when the catalogue as
a whole is cooling, and the projection floor tightens when that drift is
only weakly positive, so picks are spent only on games with a genuinely
strong path upward.

Run it with `python3 main.py [input_dir [output_dir]]` (defaults `/input`
and `/output`). For every `*.in` snapshot in the input directory it writes
`<name>.out` containing `{"ranked": [...]}` with at most ten game ids.

![make.fun competition](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)
![rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/whale99999/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/rank.svg)
![reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/whale99999/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/reward.svg)
