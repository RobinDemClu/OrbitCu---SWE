"""Report figure: cumulative excess return of the three-country cable-maker portfolio.

Usage: python scripts/report_cable_portfolio_fig.py <three_country_cum.csv> <out.png>
The CSV (output of scripts/cable_note_figures.py) holds the cumulative sum of weekly
basket-minus-index returns, in %, for Japan (JP), Korea (KR), India (IN) and the
equal-weight portfolio (EW).
"""
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

src, out = sys.argv[1], sys.argv[2]
c = pd.read_csv(src, index_col=0, parse_dates=True)
COL = {"JP": "#2166ac", "KR": "#B5602B", "IN": "#4d9a6a", "EW": "#17202B"}
NAME = {"JP": "Japan", "KR": "Korea", "IN": "India", "EW": "Equal-weight portfolio"}
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False})
f, ax = plt.subplots(figsize=(8.0, 3.0), dpi=200)
ax.axvspan(pd.Timestamp("2017-01-01"), pd.Timestamp("2019-01-31"), color="#E9E6DF", lw=0)
ax.text(pd.Timestamp("2018-01-15"), 55, "all three plants\nrunning: no position", ha="center", fontsize=7.5, color="#5B6876")
for k in ["JP", "KR", "IN"]:
    ax.plot(c.index, c[k], color=COL[k], lw=1.1, label=NAME[k])
ax.plot(c.index, c.EW, color=COL["EW"], lw=2.3, label=NAME["EW"])
for k, dy in {"JP": 0, "KR": -5, "IN": 5, "EW": 0}.items():
    ax.annotate(f"+{c[k].iloc[-1]:.0f} %", (c.index[-1], c[k].iloc[-1]), xytext=(4, dy), textcoords="offset points",
                va="center", fontsize=8, color=COL[k], fontweight="bold" if k == "EW" else "normal")
ax.set_ylabel("cumulative excess return, %")
ax.grid(axis="y", color="#e5e5e5", lw=0.6)
ax.legend(frameon=False, fontsize=8, loc="upper left", ncol=4)
ax.set_xlim(c.index[0], c.index[-1] + pd.Timedelta(days=330))
f.tight_layout(pad=0.4)
f.savefig(out)
