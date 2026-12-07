"""Robustness battery of the quant note (cable_quant_stats.py) rerun with the Japanese leg hedged beta-neutral against the
Nikkei 225 (per-stock rolling 104-week beta, lag 2 weeks), Korea and India unchanged (1:1). Exploratory (7 Dec 2026):
the frozen rule, the note and the report are not changed. Mode "frozen" reruns the same battery unchanged for comparison.
Usage: python hedges_beta_jp_battery.py [beta|frozen] [stats|extra] (extra = the additional checks of cable_quant_extra.py); outputs in <shared data>/trading/hedges_2026-12-07/battery_<mode>/."""
import os, sys, numpy as np, pandas as pd
MODE = sys.argv[1] if len(sys.argv) > 1 else "beta"
PART = sys.argv[2] if len(sys.argv) > 2 else "stats"
HERE = os.path.dirname(os.path.abspath(__file__))
patch = '''for k, v in LEGS.items(): add(k, v)
if MODE == "beta":
    def _beta_jp(win=104, lag=2):
        h = cs.fwd("^N225"); cols = []
        for t in LEGS["JP"]:
            y = cs.fwd(t).loc["2013-01-01":].reindex(idxW); hh = h.reindex(idxW)
            b = (y.rolling(win, min_periods=win // 2).cov(hh) / hh.rolling(win, min_periods=win // 2).var()).shift(lag)
            cols.append((y - b * hh).clip(-.5, .5))
        L = pd.concat(cols, axis=1); return L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
    RET["JP"] = _beta_jp()
'''
def PATCH(src):
    assert "for k, v in LEGS.items(): add(k, v)\n" in src
    return src.replace("for k, v in LEGS.items(): add(k, v)\n", patch, 1).replace("cs.OUTC + ", "OUTB + ")
if PART == "stats":
    src = PATCH(open(os.path.join(HERE, "cable_quant_stats.py")).read())
else:
    src = open(os.path.join(HERE, "cable_quant_extra.py")).read()
    line = "exec(compile(src, \"cable_quant_stats_defs\", \"exec\"))"
    assert line in src
    src = src.replace(line, "src = PATCH(src)\n" + line, 1).replace("cs.OUTC + ", "OUTB + ")
sys.argv = [sys.argv[0]]
g = {"__file__": os.path.join(HERE, "cable_quant_stats.py"), "__name__": "__main__", "MODE": MODE, "PATCH": PATCH}
import importlib.util
spec = importlib.util.spec_from_file_location("cs0", os.path.join(HERE, "cable_search.py")); cs0 = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs0)
g["OUTB"] = cs0.ps.D + f"trading/hedges_2026-12-07/battery_{MODE}/"; os.makedirs(g["OUTB"], exist_ok=True)
exec(compile(src, f"cable_quant_{PART}_patched", "exec"), g)
