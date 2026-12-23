"""Split-half MPPM(gamma=10) proof for Nuell Week Momentum.

Fetches 3y daily bars (Yahoo chart API) for the 30-name universe and
simulates the exact race format: pick the basket from bars before the
block, hold it for five sessions close-to-close, pay entry+exit costs
once per block. No lookahead. Variants around the chosen parameters
are printed so the plateau (not a single fitted point) is visible,
plus the previous race's basis for comparison.

MPPM(gamma=10), 252d/yr: -(252/9) * ln(mean((1+r)^-9)).
"""
import json, math, statistics, subprocess

UNIVERSE = ["SPY", "QQQ", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META",
            "JPM", "XOM", "UNH", "V", "MA", "COST", "HD", "PG", "JNJ",
            "WMT", "AVGO", "NFLX", "AMD", "CRM", "ORCL", "BAC", "CVX",
            "PEP", "ABBV", "MRK", "ACN", "LLY"]
BASE19 = UNIVERSE[:19]


def fetch(sym):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=3y&interval=1d"
    out = subprocess.run(["curl", "-sS", "--max-time", "30",
                          "-A", "Mozilla/5.0", url],
                         capture_output=True, text=True, timeout=40)
    doc = json.loads(out.stdout)
    res = doc["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    return {t: q["close"][i] for i, t in enumerate(res["timestamp"])
            if q["close"][i]}


def mppm(rets):
    return -(252 / 9) * math.log(sum((1 + r) ** -9 for r in rets) / len(rets))


def report(name, rets):
    h = len(rets) // 2
    print(f"{name:40s} n={len(rets)} MPPM={mppm(rets):+.3f} "
          f"h1={mppm(rets[:h]):+.3f} h2={mppm(rets[h:]):+.3f} "
          f"last120={mppm(rets[-120:]):+.3f} "
          f"sd={statistics.pstdev(rets)*100:.3f}%/d")


def basket(data, dates, idx, universe, topn, momwin, thresh=-0.02):
    rows = []
    for s in universe:
        closes = [data[s][dates[j]] for j in range(idx - momwin - 1, idx)]
        mom = closes[-1] / closes[0] - 1
        lr = [math.log(closes[i] / closes[i - 1])
              for i in range(len(closes) - 20, len(closes))]
        vol = math.sqrt(sum(x * x for x in lr) / len(lr)) or 0.01
        rows.append((s, mom, vol))
    rows.sort(key=lambda r: r[1] / r[2], reverse=True)
    picked = [r for r in rows[:topn] if r[1] > thresh]
    inv = {r[0]: 1 / r[2] for r in picked}
    tot = sum(inv.values()) or 1.0
    return {s: inv[s] / tot for s, _, _ in picked}


def simulate(data, dates, universe=UNIVERSE, topn=6, momwin=40, gross=0.9,
             cost_bps=1.0, hold=5, gate_ma=50, gate_factor=0.35):
    rets, idx = [], 130
    while idx < len(dates):
        w = basket(data, dates, idx, universe, topn, momwin)
        g = gross
        if gate_ma:
            spy = [data["SPY"][dates[j]] for j in range(idx - gate_ma, idx)]
            if spy[-1] < sum(spy) / len(spy):
                g *= gate_factor
        block = []
        for k in range(hold):
            if idx + k >= len(dates):
                break
            t, prev = dates[idx + k], dates[idx + k - 1]
            r = sum(wt * (data[s][t] / data[s][prev] - 1)
                    for s, wt in w.items())
            block.append(g * r)
        if block:
            block[0] -= 2 * cost_bps / 10000 * g
            rets.extend(block)
        idx += hold
    return rets


if __name__ == "__main__":
    data = {s: fetch(s) for s in UNIVERSE}
    dates = sorted(set.intersection(*[set(v) for v in data.values()]))
    print("symbols", len(data), "trading days", len(dates))
    report("prev basis top12 mom60 g0.5 daily",
           simulate(data, dates, BASE19, 12, 60, 0.5, hold=1, gate_ma=None))
    report("chosen top6 mom40 g0.9 gate.35 1bp", simulate(data, dates))
    report("chosen 2bp", simulate(data, dates, cost_bps=2.0))
    report("chosen 5bp", simulate(data, dates, cost_bps=5.0))
    for name, kw in (("gross 0.7", dict(gross=0.7)),
                     ("gross 1.0", dict(gross=1.0)),
                     ("top5", dict(topn=5)),
                     ("top8", dict(topn=8)),
                     ("mom20", dict(momwin=20)),
                     ("mom60", dict(momwin=60)),
                     ("gate x0.25", dict(gate_factor=0.25)),
                     ("gate x0.5", dict(gate_factor=0.5)),
                     ("no gate", dict(gate_ma=None))):
        report("variant " + name, simulate(data, dates, **kw))
    wk = [math.prod(1 + r for r in simulate(data, dates)[i:i + 5]) - 1
          for i in range(0, 620 - 4, 5)]
    print(f"chosen weeks={len(wk)} P(week>0)="
          f"{sum(1 for x in wk if x > 0) / len(wk):.1%} "
          f"median={statistics.median(wk):+.2%} worst={min(wk):+.2%}")
