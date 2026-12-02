"""Figure so2_annual.png: yearly SO2 emission at six smelters.

A bar is filled when the year is clearly above zero (more than 3 standard
errors), pale otherwise; 2026 is a partial year, hatched and not counted.
Usage: python scripts/fig_so2_annual.py DATA_DIR OUT_PNG
"""
import sys
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

data, out = sys.argv[1], sys.argv[2]
d = pd.read_csv(f"{data}/so2/results_2022_2026/so2_emissions_annual.csv")
VERS = {2022: "v2.3", 2023: "v2.4", 2024: "v2.6", 2025: "v2.7", 2026: "v2.8"}
SITES = [("RU-NORILSK-CU", "Norilsk (Russia)"), ("IR-SARCHESHMEH", "Sarcheshmeh (Iran)"),
         ("CN-JINCHANG", "Jinchang (China)"), ("CL-CHUQUI", "Chuquicamata (Chile)"),
         ("JP-SAGANOSEKI", "Saganoseki (Japan)"), ("PE-ILO", "Ilo (Peru)")]
C = "#b5602b"; PALE = "#ecd3c3"
fig, axes = plt.subplots(2, 3, figsize=(7.6, 4.9))
for ax, (sid, name) in zip(axes.flat, SITES):
    s = d[d.site_id == sid].sort_values("period")
    yrs = s.period.astype(int).tolist()
    seen = sum((s.t_stat > 3) & (s.period < 2026))
    for i, r in enumerate(s.itertuples()):
        y = int(r.period)
        if y == 2026:
            kw = dict(color="white", edgecolor=C, hatch="////", linewidth=1)
        elif r.t_stat > 3:
            kw = dict(color=C)
        else:
            kw = dict(color=PALE, edgecolor=C, linewidth=0.8)
        ax.bar(i, r.E_kt_yr, width=0.6, **kw)
        ax.errorbar(i, r.E_kt_yr, yerr=2 * r.E_se_kt_yr, color="#222", capsize=3, lw=1)
    ax.axhline(0, color="#667", lw=0.8)
    ax.set_xticks(range(len(yrs)))
    ax.set_xticklabels([f"{y}\n{VERS[y]}" for y in yrs], fontsize=7, color="#555")
    ax.tick_params(axis="y", labelsize=8)
    label = {4: "seen every year", 0: "never seen"}.get(seen, f"seen {seen} of 4 years")
    ax.set_title(f"{name}\n{label}", fontsize=8.5, loc="left")
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    ax.grid(axis="y", color="#e3e6ea", lw=0.6); ax.set_axisbelow(True)
axes[0, 0].set_ylabel("SO$_2$, kt per year", fontsize=8)
axes[1, 0].set_ylabel("SO$_2$, kt per year", fontsize=8)
fig.legend(handles=[Patch(color=C, label="seen: above zero by more than 3 standard errors"),
                    Patch(facecolor=PALE, edgecolor=C, label="not seen"),
                    Patch(facecolor="white", edgecolor=C, hatch="////", label="2026, partial year (not counted)")],
           loc="lower center", ncol=3, fontsize=7, frameon=False)
fig.tight_layout(rect=(0, 0.05, 1, 1))
fig.savefig(out, dpi=200)
