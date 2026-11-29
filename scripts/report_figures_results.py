"""Figures of the 'Can satellites tell whether a smelter runs?' section of the report.

Reads the VIIRS day masks (both satellites), the monthly image scores and the registry,
and writes three figures into docs/latex/figures/:
  smelter_confirmation.png  hot days per smelter over the last 12 months, by starting evidence grade
  monthly_heat_all.png      hot days per month for every smelter
  image_scores_events.png   share of hot images around three published shutdowns
Usage: python scripts/report_figures_results.py [data folder] (default /mnt/project-files/data)
"""
import sys, pandas as pd, numpy as np, matplotlib
matplotlib.use('Agg'); import matplotlib.pyplot as plt
from pathlib import Path

D = Path(sys.argv[1] if len(sys.argv) > 1 else '/mnt/project-files/data')
ROOT = Path(__file__).resolve().parents[1]; OUT = ROOT / 'docs/latex/figures'
reg = pd.read_csv(ROOT / 'data/registry/smelter_sites.csv').set_index('id')
END = pd.Period('2026-10', 'M'); MONTHS = pd.period_range(END - 11, END, freq='M').astype(str)
GREEN, AMBER, GREY, INK = '#2E7D4F', '#C98A1B', '#A3A9B1', '#222222'

def hot_days():
    m = pd.concat([pd.read_csv(D / f'production/{s}_site_masks.csv') for s in ('snpp', 'noaa20')])
    m['mask'] = m['mask'].apply(lambda h: int(str(h), 16))
    u = m.groupby(['site_id', 'month'])['mask'].agg(lambda s: np.bitwise_or.reduce(s.values)).reset_index()
    u['days'] = u['mask'].apply(lambda x: bin(x).count('1'))
    return u.pivot(index='site_id', columns='month', values='days').reindex(reg.index).fillna(0)

days = hot_days()
img = pd.read_csv(D / 'image_scores/image_scores_monthly.csv')
img12 = img[img.month.isin(MONTHS)].groupby('site_id')[['n_usable', 'n_hot']].sum().reindex(reg.index).fillna(0)
s = pd.DataFrame({'name': reg.smelter, 'grade': reg.operator_check,
                  'viirs': days.reindex(columns=MONTHS).fillna(0).sum(axis=1).astype(int),
                  'img_hot': img12.n_hot.astype(int), 'img_use': img12.n_usable.astype(int)})
s['img_share'] = s.img_hot / s.img_use.replace(0, np.nan)
# verdict: seen running = hot on >= 50 days a year or on >= 30 % of usable images
s['verdict'] = np.where((s.viirs >= 50) | (s.img_share >= 0.30), 'running',
                np.where((s.viirs >= 10) | (s.img_share >= 0.10), 'weak', 'none'))
s.to_csv(D / 'image_scores/site_confirmation_12m.csv')
print(pd.crosstab(s.grade, s.verdict))
COL = {'running': GREEN, 'weak': AMBER, 'none': GREY}

# ---- figure 1: confirmation by grade
TITLE = {'A': 'Grade A: operator confirms activity and gives capacity (8)',
         'B': 'Grade B: operator confirms activity (11)',
         'C': 'Grade C: no recent operator confirmation (10)'}
fig, axs = plt.subplots(3, 1, figsize=(8, 9.2), dpi=200, sharex=True,
                        gridspec_kw={'height_ratios': [8, 11, 10]})
for ax, g in zip(axs, 'ABC'):
    t = s[s.grade == g].sort_values('viirs')
    y = np.arange(len(t))
    ax.barh(y, t.viirs, color=[COL[v] for v in t.verdict], height=0.7)
    ax.set_yticks(y); ax.set_yticklabels([n.split(' (')[0] for n in t.name], fontsize=8)
    for yi, (_, r) in zip(y, t.iterrows()):
        txt = f"{r.viirs}" + (f"   images {r.img_hot}/{r.img_use} hot" if r.img_use else '')
        ax.text(r.viirs + 4, yi, txt, va='center', fontsize=6.8, color='#444')
    ax.set_title(TITLE[g], fontsize=9, loc='left', color=INK)
    ax.axvline(50, color='#B5562B', ls=':', lw=1)
    for sp in ('top', 'right'): ax.spines[sp].set_visible(False)
axs[-1].set_xlabel('Days with VIIRS heat within 1.5 km of the furnace, Nov 2025 - Oct 2026 (both satellites)', fontsize=8)
axs[-1].set_xlim(0, 420)
h = [plt.Rectangle((0, 0), 1, 1, color=c) for c in (GREEN, AMBER, GREY)]
axs[0].legend(h, ['seen running', 'weak signal', 'not visible'], fontsize=7.5, loc='lower right', frameon=False)
axs[0].text(52, len(s[s.grade == 'A']) - 0.6, '50 days', fontsize=6.5, color='#B5562B')
fig.tight_layout(); fig.savefig(OUT / 'smelter_confirmation.png'); plt.close(fig)

# ---- figure 2: monthly heat of every smelter
order = s.assign(o=s.grade.map({'A': 0, 'B': 1, 'C': 2})).sort_values(['o', 'viirs'], ascending=[True, False]).index
M = days.reindex(index=order, columns=MONTHS).fillna(0).values
fig, ax = plt.subplots(figsize=(8, 8.6), dpi=200)
im = ax.imshow(M, cmap='YlOrRd', vmin=0, vmax=31, aspect='auto')
for i in range(M.shape[0]):
    for j in range(M.shape[1]):
        ax.text(j, i, int(M[i, j]), ha='center', va='center', fontsize=6, color='white' if M[i, j] > 18 else '#333')
ax.set_yticks(range(len(order)))
ax.set_yticklabels([f"{s.grade[k]}  {s.name[k].split(' (')[0]}" for k in order], fontsize=7.5)
ax.set_xticks(range(12)); ax.set_xticklabels([pd.Period(m).strftime('%b\n%y') for m in MONTHS], fontsize=7)
for b in np.cumsum([ (s.grade == g).sum() for g in 'AB']): ax.axhline(b - 0.5, color='k', lw=1)
cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02); cb.set_label('days with VIIRS heat in the month', fontsize=7.5)
fig.tight_layout(); fig.savefig(OUT / 'monthly_heat_all.png'); plt.close(fig)

# ---- figure 3: images around three published events
img['t'] = pd.PeriodIndex(img.month, freq='M').to_timestamp()
EV = [('DE-HAMBURG', 'Hamburg (Aurubis): planned shutdown, published by the operator', '2024-05-01', '2024-07-31'),
      ('BG-PIRDOP', 'Pirdop (Aurubis): planned shutdown, published by the operator', '2025-04-01', '2025-06-30'),
      ('ID-MANYAR', 'Manyar (Freeport): fire in October 2024, restart in mid-2025', '2024-10-15', '2025-05-31')]
fig, axs = plt.subplots(3, 1, figsize=(8, 7.2), dpi=200, sharex=True)
for ax, (sid, name, a, b) in zip(axs, EV):
    g = img[(img.site_id == sid) & (img.t >= '2023-01-01') & (img.n_usable > 0)].sort_values('t')
    a, b = pd.Timestamp(a), pd.Timestamp(b)
    ax.axvspan(a, b, color='#E8E1D8', lw=0); ax.text(a, 104, ' event', fontsize=6.5, color='#7a6a58')
    ax.plot(g.t, 100 * g.hot_share, '-', color='#D9B8A6', lw=0.8)
    ax.plot(g.t, 100 * g.hot_share, 'o', ms=3.4, color='#B5562B')
    if sid != 'ID-MANYAR':
        def share(x, y):
            k = g[(g.t >= x) & (g.t <= y)]; return 100 * k.n_hot.sum() / max(k.n_usable.sum(), 1)
        bef, dur, aft = share(a - pd.DateOffset(years=1), a - pd.Timedelta(days=1)), share(a, b), share(b + pd.Timedelta(days=1), b + pd.DateOffset(years=1))
        name = name + f'\nhot images: {bef:.0f} % in the year before, {dur:.0f} % during, {aft:.0f} % in the year after'
        print(sid, round(bef), round(dur), round(aft))
    ax.set_ylim(-5, 115); ax.set_yticks([0, 50, 100]); ax.set_yticklabels(['0 %', '50 %', '100 %'], fontsize=7.5)
    ax.set_title(name, fontsize=8.3, loc='left')
    for sp in ('top', 'right'): ax.spines[sp].set_visible(False)
    ax.grid(axis='y', color='#eee'); ax.set_axisbelow(True); ax.tick_params(axis='x', labelsize=7.5)
axs[1].set_ylabel('share of the month\'s usable images showing hot pixels', fontsize=8)
fig.tight_layout(); fig.savefig(OUT / 'image_scores_events.png'); plt.close(fig)
