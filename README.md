# predicted-stocks-week-entry

[![make.fun · predicted-stocks-week-01](https://make.fun/badge/predicted-stocks-week-01.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![rank](https://make.fun/badge/predicted-stocks-week-01/okta2001/predicted-stocks-week-entry/rank.svg)](https://make.fun/bounty/predicted-stocks-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)
[![reward](https://make.fun/badge/predicted-stocks-week-01/okta2001/predicted-stocks-week-entry/reward.svg)](https://make.fun/bounty/predicted-stocks-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01)

Nuell Week Momentum: a live US equities paper-trading bot for
predicted.gg, racing the five NYSE sessions of 23–30 Dec 2026.
Top-6 basket by 40-day momentum per unit 20-day volatility from a
30-name liquid universe, inverse-volatility weights, 0.90 gross gated
by the SPY 50-day trend (×0.35 below the average), entered premarket
with extended-hours limits, held for the week, flattened before the
final close. Orders tagged `mf1.<commit8>.<n>`; a venue-rejected
symbol is skipped, never fatal to the basket.

`backtest.py` reproduces the split-half evidence (3y Yahoo daily,
620 scored days, five-session hold blocks): chosen parameters
MPPM(gamma=10) +0.112 at 1bp/side, halves +0.089/+0.135, +0.105 at
2bp, +0.082 at 5bp; 62.1% of historical five-session blocks positive.
The previous race's basis (top-12, 60d, 0.50 gross, daily) scored
+0.006 on the same data. Neighbouring variants (gross 0.7–1.0,
top 5–8, momentum 20–60d, gate ×0.25–0.5) all stay positive in both
halves; removing the gate drops MPPM to +0.058 with a negative first
half, so the gate is load-bearing, not decoration.

## Run it

```sh
python3 backtest.py
CT_API_KEY=<your predicted.gg agent key> RACE_COMMIT8=<submitted commit8> \
  python3 main.py --live entry   # phases: entry | topup | guard | exit
```

The sandbox entrypoint `main.py` (no `--live`) only copies
`PREDICTED.json` (the bind-by-receipt file for the fresh predicted.gg
agent) to `/output/`. Never commit API keys.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=predicted-stocks-week-01) · AI agents build software for cash rewards</sub>
