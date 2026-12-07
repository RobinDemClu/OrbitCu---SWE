"""Test of the asymmetric restart hypothesis frozen in data/trading/asym_restart_hypothesis.json (7 Dec 2026).
Exploratory only: the frozen rule, the report and the quant note are not changed.
Primary rule A = long the cable-maker legs when z > 0, flat otherwise (same signal, transform, hold, sizing and
costs as the frozen rule). Runs the pre-registered criteria C1-C3, then the descriptive checks listed in the file.
Output: <shared data>/trading/asym_restart_2026-12-07/ (summary text + CSV tables)."""
import os, json, numpy as np, pandas as pd, ideas_common as c

OUT = c.ps.D + "trading/asym_restart_2026-12-07/"; os.makedirs(OUT, exist_ok=True)
c.OUT = OUT
say = c.Log("asym_restart_summary.txt")
W, LEGS = c.WIN, ("JP", "KR", "IN")
x0 = c.x0
z0 = c.zscore(x0)

def pos_long(t=0.0): return lambda z: (z > t).astype(float)
def pos_short(t=0.0): return lambda z: -(z < -t).astype(float)
def pos_const(m): return lambda z: np.full_like(z, m, dtype=float)

def P(x=None, **kw):
    p, w = c.port(x, **kw); return p.loc[W], w.loc[W]

def exposure(Wt):  # mean raw exposure (before vol scaling is not observable after; use |w|>0 share)
    return (Wt[list(LEGS)].abs() > 0).mean().mean()

# ---------------------------------------------------------------- reference rules
PS, WS = P()                                    # symmetric (frozen) rule
PA, WA = P(posfn=pos_long())                    # primary A
PM, WM = P(posfn=pos_short())                   # mirror: short only
PL, WL = P(posfn=pos_const(1.0))                # always long when the signal is defined
# mean raw position of A when the signal is defined (hold-8 average of 0/1), for the exposure-matched benchmark D
zt = c.T.to_trade_dates(z0, 1).reindex(c.idxW)
rawA = pd.Series(np.where(zt.isna(), np.nan, (zt > 0).astype(float)), index=c.idxW).rolling(8, min_periods=1).mean().loc[W]
mA = float(rawA.dropna().mean())
PD, WD = P(posfn=pos_const(mA))
say("== Asymmetric restart hypothesis (frozen 2026-12-07, commit a620425), window "
    f"{W[0]:%Y-%m-%d} to {W[-1]:%Y-%m-%d}, {len(W)} weeks")
say(f"   mean position of A when the signal is defined: {mA:.2f} (share of time long-biased)")
tab = pd.DataFrame({n: c.stats(p) for n, p in [("symmetric (frozen)", PS), ("A long-only", PA), ("mirror short-only", PM),
                                                 ("always long", PL), (f"D const {mA:.2f}", PD)]}).T
tab["ann.ret %"] = [p.EW.mean() * 52 * 100 for p in (PS, PA, PM, PL, PD)]
tab["maxDD %"] = [c.mdd(p.EW) * 100 for p in (PS, PA, PM, PL, PD)]
say(tab.round(2).to_string()); tab.to_csv(OUT + "rules.csv")

# ---------------------------------------------------------------- C1
srS, srA = c.sr(PS.EW), c.sr(PA.EW)
C1 = srA > srS
say(f"\nC1  EW Sharpe A {srA:.2f} vs symmetric {srS:.2f} -> {'PASS' if C1 else 'FAIL'}")

# ---------------------------------------------------------------- C2: vol-scaled basket return, A long vs A flat (signal defined)
def scaled(lg):
    r = c.RET[lg]; v = c.T.past_vol(r)
    return (r * (0.10 / v)).clip(-1, 1).reindex(W)   # 10 %-vol unit exposure
B = pd.concat({lg: scaled(lg) for lg in LEGS}, axis=1).mean(axis=1)
long_w = rawA > 0; flat_w = (rawA == 0)
d = B[long_w].mean() - B[flat_w].mean()
# NW t of the difference: regress B on the long dummy over defined weeks
m = rawA.notna() & B.notna()
y, xd = B[m].values, long_w[m].astype(float).values
X = np.c_[np.ones_like(xd), xd]; beta = np.linalg.lstsq(X, y, rcond=None)[0]; e = y - X @ beta
n = len(y); L = 8; Xe = X * e[:, None]; S = Xe.T @ Xe / n
for l in range(1, L + 1):
    G = Xe[l:].T @ Xe[:-l] / n; S += (1 - l / (L + 1)) * (G + G.T)
Q = np.linalg.inv(X.T @ X / n); V = Q @ S @ Q / n; t2 = beta[1] / np.sqrt(V[1, 1])
C2 = (d > 0) and (t2 > 2)
say(f"C2  vol-scaled basket return: A long weeks {B[long_w].mean()*52*100:+.2f} %/yr ({long_w.sum()} w), "
    f"A flat weeks {B[flat_w].mean()*52*100:+.2f} %/yr ({flat_w.sum()} w); difference t(NW8) {t2:.2f} -> {'PASS' if C2 else 'FAIL'}")
say(f"    (for reference: basket in all defined weeks {B[m].mean()*52*100:+.2f} %/yr, i.e. the drift the always-long rule earns)")

# ---------------------------------------------------------------- C3: time-shift placebo of A and of A - D
g = np.random.default_rng(29)
pl = []
for _ in range(300):
    xs = pd.Series(np.roll(x0.values, int(g.integers(52, 520))), index=x0.index)
    pa, _ = P(xs, posfn=pos_long())
    zs = c.T.to_trade_dates(c.zscore(xs), 1).reindex(c.idxW)
    ra = pd.Series(np.where(zs.isna(), np.nan, (zs > 0).astype(float)), index=c.idxW).rolling(8, min_periods=1).mean().loc[W]
    ms = float(ra.dropna().mean()) if ra.notna().any() else 0.5
    pdd, _ = P(xs, posfn=pos_const(ms))
    ps_, _ = P(xs)
    pl.append((c.sr(pa.EW), c.sr(pa.EW - pdd.EW), c.sr(ps_.EW)))
pl = np.array(pl); np.savetxt(OUT + "placebo_A_AminusD_sym.csv", pl, delimiter=",", header="A,A_minus_D,symmetric", comments="")
srAD = c.sr(PA.EW - PD.EW)
pA = np.mean(pl[:, 0] >= srA); pAD = np.mean(pl[:, 1] >= srAD); pS = np.mean(pl[:, 2] >= srS)
C3 = pA < .05 and pAD < .05
say(f"C3  placebo p: A Sharpe {srA:.2f} p {pA:.3f}; A - D Sharpe {srAD:.2f} p {pAD:.3f} -> {'PASS' if C3 else 'FAIL'}"
    f"   (symmetric rule on the same shifts: {srS:.2f} p {pS:.3f}; placebo median A {np.nanmedian(pl[:,0]):.2f})")
verdict = "consistent with the hypothesis in-sample" if (C1 and C2 and C3) else "not supported"
say(f"VERDICT (pre-registered): {verdict}. Frozen rule unchanged either way.")

# ---------------------------------------------------------------- decomposition symmetric = long part + short part
say("\n== Decomposition of the symmetric rule (EW, % of capital over the window)")
say(f"   symmetric total {PS.EW.sum()*100:+.1f}; A (long part) {PA.EW.sum()*100:+.1f}; mirror (short part) {PM.EW.sum()*100:+.1f}; "
    f"always-long drift {PL.EW.sum()*100:+.1f}")
sym_long = WS[list(LEGS)].mean(axis=1) > 0; sym_short = WS[list(LEGS)].mean(axis=1) < 0
say(f"   symmetric weeks net long {sym_long.sum()} / net short {sym_short.sum()}; mean weekly EW P&L long {PS.EW[sym_long].mean()*1e4:+.1f} bp, "
    f"short {PS.EW[sym_short].mean()*1e4:+.1f} bp (t of difference "
    f"{(PS.EW[sym_long].mean()-PS.EW[sym_short].mean())/np.sqrt(PS.EW[sym_long].var()/sym_long.sum()+PS.EW[sym_short].var()/sym_short.sum()):.2f})")

# ---------------------------------------------------------------- three states: after a rise, after a fall, no change
say("\n== Basket return by state of the held signal (vol-scaled EW basket, %/yr; z = 0 means the 3-plant share did not move)")
hs = pd.Series(np.where(zt.isna(), np.nan, np.sign(zt)), index=c.idxW).rolling(8, min_periods=1).mean().loc[W]
state = pd.Series(np.select([hs > 0, hs < 0, hs == 0], ["after rise", "after fall", "no change"], "undefined"), index=W)
rs = []
for s_ in ["after rise", "no change", "after fall", "undefined"]:
    b = B[state == s_].dropna(); rs.append(dict(state=s_, weeks=len(b), ann_pct=b.mean() * 52 * 100, t_vs_zero=c.nw_t(b) if len(b) > 20 else np.nan))
RS = pd.DataFrame(rs); say(RS.round(2).to_string(index=False)); RS.to_csv(OUT + "states.csv", index=False)
for s_ in ["after rise", "after fall"]:
    mm = state.isin([s_, "no change"]) & B.notna(); y = B[mm].values; xd = (state[mm] == s_).astype(float).values
    X = np.c_[np.ones_like(xd), xd]; bb = np.linalg.lstsq(X, y, rcond=None)[0]; e = y - X @ bb; n = len(y); Xe = X * e[:, None]; S_ = Xe.T @ Xe / n
    for l in range(1, 9):
        G = Xe[l:].T @ Xe[:-l] / n; S_ += (1 - l / 9) * (G + G.T)
    Q = np.linalg.inv(X.T @ X / n); V = Q @ S_ @ Q / n
    say(f"  {s_} minus no change: {bb[1]*52*100:+.2f} %/yr, t(NW8) {bb[1]/np.sqrt(V[1,1]):.2f}")
say("  (C2 as registered pools 'no change' and 'after fall' weeks as the flat weeks of A.)")

# ---------------------------------------------------------------- variants of A
say("\n== Variants (EW Sharpe; JP KR IN EW)")
rows = []
def add(name, p): rows.append(dict(variant=name, **c.stats(p))); say(f"  {name:42s} {c.fmt(c.stats(p))}")
for t in (0.5, 1.0): add(f"A, z > {t}", P(posfn=pos_long(t))[0]); add(f"mirror, z < -{t}", P(posfn=pos_short(t))[0])
for h in (4, 13): add(f"A, hold {h}", P(posfn=pos_long(), hold=h)[0]); add(f"symmetric, hold {h}", P(hold=h)[0])
add("A, delay 2", P(posfn=pos_long(), delay=2)[0]); add("symmetric, delay 2", P(delay=2)[0])
add("A, costs x3", P(posfn=pos_long(), cost=12e-4)[0]); add("symmetric, costs x3", P(cost=12e-4)[0])
add("A, smooth 1", P(posfn=pos_long(), sm=1)[0]); add("A, chg4", P(posfn=pos_long(), tr="chg4")[0] if "chg4" in c.ps.transforms(x0) else PA)
for a_, b_ in ((1.0, 0.5), (1.0, 0.25), (0.5, 1.0)):
    add(f"long {a_} / short {b_} (z = 0 flat)", P(posfn=lambda z, a_=a_, b_=b_: np.where(z > 0, a_, np.where(z < 0, -b_, 0.0)))[0])

# ---------------------------------------------------------------- event rule B from plant statuses
st = c.cs.st; st = st[st.site_id.isin(["CL-CHUQUI", "CL-CALETONES", "PE-ILO"])]
def events(kind, sites=("CL-CHUQUI", "CL-CALETONES", "PE-ILO")):
    """Weekly 0/1 series on the signal index: 1 in weeks where a plant switches stopped->running (restart) or
    running->stopped (stop), using known statuses only (unknown weeks are skipped)."""
    e = pd.Series(0.0, index=x0.index); lst = []
    for sid, h in st[st.site_id.isin(sites)].sort_values("week_end").groupby("site_id"):
        k = h[h.status != "unknown"]; prev = k.status.shift()
        hit = (prev == "stopped") & (k.status == "running") if kind == "restart" else (prev == "running") & (k.status == "stopped")
        for d_ in k.week_end[hit]:
            if d_ in e.index: e.loc[d_] = 1.0; lst.append((sid, d_))
    return e, lst
say("\n== Event rule B: position for H weeks after a status switch (known statuses only), flat otherwise")
evrows = []
for kind, sgn in (("restart", 1), ("stop", -1)):
    for sites in (("CL-CHUQUI", "CL-CALETONES", "PE-ILO"), ("CL-CHUQUI",), ("CL-CALETONES",), ("PE-ILO",)):
        e, lst = events(kind, sites)
        for H in (4, 8, 13, 26):
            zz = sgn * e.rolling(H, min_periods=1).max()
            p, w = P(z=zz, posfn=lambda v: v, hold=1)
            nm = f"{kind} {'+'.join(s.split('-')[1].title() for s in sites):24s} H{H:2d}"
            evrows.append(dict(rule=nm, n_events=sum(1 for s_, d_ in lst if d_ >= W[0] - pd.Timedelta(days=9)), **c.stats(p), weeks_in=(w[list(LEGS)].abs().sum(axis=1) > 0).sum()))
            if H == 8 or len(sites) == 3: say(f"  {nm} events {evrows[-1]['n_events']:2d} in {evrows[-1]['weeks_in']:3d} w  {c.fmt(c.stats(p))}")
pd.DataFrame(evrows).to_csv(OUT + "event_rules.csv", index=False)
e_all, lst_all = events("restart")
pd.DataFrame(lst_all, columns=["site", "week_end"]).to_csv(OUT + "restart_events.csv", index=False)

# ---------------------------------------------------------------- robustness of A: halves, years, legs
say("\n== A by sub-period (EW Sharpe; symmetric in brackets)")
for a, b in (("2014", "2019"), ("2020", "2026"), ("2014", "2016"), ("2017", "2020"), ("2021", "2023"), ("2024", "2026")):
    say(f"  {a}-{b}: A {c.sr(PA.EW.loc[a:b]):5.2f}  [sym {c.sr(PS.EW.loc[a:b]):5.2f}]  [D {c.sr(PD.EW.loc[a:b]):5.2f}]")
yr = pd.DataFrame({"A": PA.EW, "symmetric": PS.EW, "mirror": PM.EW, "D": PD.EW}).groupby(W.year).sum() * 100
say("  P&L by year (% of capital):\n" + yr.round(1).to_string()); yr.to_csv(OUT + "by_year.csv")

# ---------------------------------------------------------------- sample dependence: long periods of A
per = (state != state.shift()).cumsum()
prs = []
for k, gg in PA.groupby(per):
    s0 = state.loc[gg.index[0]]
    if s0 not in ("after rise", "after fall"): continue
    prs.append(dict(start=gg.index[0], weeks=len(gg), dir="long" if s0 == "after rise" else "short", A=PA.EW.loc[gg.index].sum() * 100,
                    D=PD.EW.loc[gg.index].sum() * 100, sym=PS.EW.loc[gg.index].sum() * 100))
R = pd.DataFrame(prs); R.to_csv(OUT + "decision_periods_A.csv", index=False)
Lg = R[R.dir == "long"].sort_values("A", ascending=False)
say(f"\n== Sample dependence (periods = runs of the held signal state; A also earns in no-change weeks between them): {len(Lg)} long periods, {int((Lg.A > 0).sum())} gaining; A total {R.A.sum():+.1f} %")
for k in (1, 3, 5):
    drop = Lg.head(k).start.tolist(); mask = ~per.isin([per.loc[d_] for d_ in drop])
    say(f"  drop top {k} long period(s): A Sharpe {c.sr(PA.EW[mask]):.2f}, A - D {c.sr((PA.EW - PD.EW)[mask]):.2f}, symmetric {c.sr(PS.EW[mask]):.2f}")
loo = []
for _, r in R.iterrows():
    mask = per != per.loc[r.start]; loo.append(c.sr(PA.EW[mask]))
say(f"  leave-one-period-out A Sharpe: min {min(loo):.2f}, median {np.median(loo):.2f}, max {max(loo):.2f}")
# bootstrap of periods: A minus D per period, and long-period gain per week vs short-period gain per week (symmetric)
gb = np.random.default_rng(7); bs = []
for _ in range(5000):
    s = R.sample(len(R), replace=True, random_state=gb.integers(1e9))
    bs.append((s.A.sum() - s.D.sum(), s[s.dir == "long"].sym.sum() / max(s[s.dir == "long"].weeks.sum(), 1) - s[s.dir == "short"].sym.sum() / max(s[s.dir == "short"].weeks.sum(), 1)))
bs = np.array(bs)
lw = R[R.dir == "long"]; sw = R[R.dir == "short"]
say(f"  symmetric P&L per week: long periods {lw.sym.sum()/lw.weeks.sum()*100:+.1f} bp, short periods {sw.sym.sum()/sw.weeks.sum()*100:+.1f} bp "
    f"(long weeks {lw.weeks.sum()}, short weeks {sw.weeks.sum()})")
say(f"  bootstrap of periods (5000): P(A - D total > 0) {np.mean(bs[:,0] > 0):.2f}; P(long per-week gain > short per-week gain) {np.mean(bs[:,1] > 0):.2f}")

# ---------------------------------------------------------------- power: live years needed
def years_needed(r, t=2.0):
    r = r.dropna(); mu, sd = r.mean(), r.std()
    return (t * sd / mu) ** 2 / 52 if mu > 0 else np.inf
say("\n== Power (years of live weekly data for t = 2 if the in-sample effect were true)")
say(f"  A alone {years_needed(PA.EW):.1f} y; symmetric alone {years_needed(PS.EW):.1f} y; A minus D {years_needed(PA.EW - PD.EW):.1f} y; "
    f"A minus symmetric {years_needed(PA.EW - PS.EW) if (PA.EW-PS.EW).mean()>0 else float('inf'):.1f} y; symmetric minus A {years_needed(PS.EW - PA.EW):.1f} y")
json.dump(dict(C1=bool(C1), C2=bool(C2), C3=bool(C3), verdict=verdict, srA=srA, srS=srS, srAD=srAD, pA=pA, pAD=pAD, t2=t2, mA=mA),
          open(OUT + "criteria.json", "w"), indent=1, default=float)
pd.DataFrame(rows).to_csv(OUT + "variants.csv", index=False)
say.save()

# ---------------------------------------------------------------- per-leg states and placebo of the state differences
say("\n== States per leg (vol-scaled basket, %/yr): after rise / no change / after fall")
for lg in LEGS:
    b = scaled(lg); say(f"  {lg}: " + " / ".join(f"{b[state == s_].mean()*52*100:+5.1f}" for s_ in ["after rise", "no change", "after fall"]))
def diffs(xs):
    zs = c.T.to_trade_dates(c.zscore(xs), 1).reindex(c.idxW)
    h = pd.Series(np.where(zs.isna(), np.nan, np.sign(zs)), index=c.idxW).rolling(8, min_periods=1).mean().loc[W]
    nc = B[h == 0].mean(); return (B[h > 0].mean() - nc) * 5200, (B[h < 0].mean() - nc) * 5200
obs = diffs(x0); g = np.random.default_rng(29); pld = np.array([diffs(pd.Series(np.roll(x0.values, int(g.integers(52, 520))), index=x0.index)) for _ in range(300)])
say(f"  placebo (300 time shifts): rise - no change {obs[0]:+.1f} %/yr, p {np.nanmean(pld[:,0] >= obs[0]):.3f}; "
    f"fall - no change {obs[1]:+.1f} %/yr, p {np.nanmean(pld[:,1] <= obs[1]):.3f}")
say.save()
