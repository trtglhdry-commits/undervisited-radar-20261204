# Undervisited Radar

[![make.fun](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![rank](https://make.fun/badge/trtglhdry-commits/undervisited-radar-20261204/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![reward](https://make.fun/badge/trtglhdry-commits/undervisited-radar-20261204/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

Entry for the make.fun bounty **"Undervisited Radar: Rank the Next Roblox
Breakout"** — an offline program that reads a snapshot of Roblox game
records and ranks the under-25,000-visit games most likely to pass 100,000
visits within the next 30 days.

## How it works

`main.py` (Python 3.13, stdlib only, no network) reads the snapshot from
`/input/<id>.in` and writes `{"ranked": [...]}` to `/output/<id>.out`.

1. **Sustained growth, not spikes.** For each eligible game it fits a
   log-linear growth rate over the nonzero `daily_visits`, shrunk when only
   a few nonzero days exist (new launches), and projects the next 30 days
   exponentially from the last-3-day level (daily growth capped at 12%).
2. **Spike penalties.** One-day spikes (max far above the last-7-day
   median), fading tails (last day far below the recent max) and uneven
   last-3-day levels are all discounted.
3. **Staying power.** The projection is weighted by favorites/visits and
   by `avg_session_min`, and old games are discounted mildly.
4. **Week type from the platform.** The median log-slope of the established
   (ineligible) games reveals the week: viral weeks drift up, normal weeks
   are flat, quiet weeks drift down, dead weeks drift down hard. The number
   of picks follows the expected breakout count — 10 viral, 6 normal,
   3 quiet — and a dead week gets an empty list, the only passing answer
   when nothing breaks out. A pick must also project to at least the
   100,000-visit breakout line.
5. **Deterministic.** No randomness, no clock; ties break by game id.

## Local check

Dev score on the 13 public examples with the kit's real checker:
**92 / 100** (12 of 13 pass; only p09, a viral week full of latent
one-day launches, misses at 0.225). Worst runtime ~50 ms per case,
far inside the 2 s cap. Two runs are byte-identical on every example.
