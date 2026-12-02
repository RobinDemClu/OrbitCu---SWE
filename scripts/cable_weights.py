"""Country weights for the three-country cable-maker portfolio (Japan, Korea, India), with overfitting controls.
Exploratory, not in the report (2 Dec 2026). Legs: candidate signal (Americas running share, chg8, smooth 4, sign,
hold 8, 10 % vol target, 4 bp), each leg = equal-weight basket of the country's cable makers minus its home index.
Methods compared out of sample (walk-forward, weights fixed each January from 2017 on past data only):
  EW (1/3 each, no estimation) · inverse volatility · minimum variance (Ledoit-Wolf shrunk covariance) ·
  max Sharpe on a 0.1 simplex grid · max Sharpe with the means shrunk halfway to their common average.
Controls: stationary block bootstrap of the out-of-sample Sharpe difference vs EW; probability of backtest
overfitting (CSCV, Bailey et al. 2017) of choosing the best grid weight in sample; deflated Sharpe of the
in-sample best grid weight (66 trials); and a country-selection placebo: with time-shifted signals, Japan plus the
best two of the nine other countries (picked in sample), so that picking Korea and India after the search is paid for.
Usage: CABLE_WORK=<dir> python cable_weights.py"""
import os, sys, itertools, importlib.util, numpy as np, pandas as pd
from scipy.stats import norm, skew, kurtosis
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("cs", os.path.join(HERE, "cable_search.py")); cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
idxW, SIG, RET = cs.idxW, cs.SIG, cs.RET
lines = []
def say(s): print(s, flush=True); lines.append(s)
def add(name, tks):
    L = pd.concat([(cs.fwd(t) - cs.fwd(cs.home(t))).loc["2013-01-01":].clip(-.5, .5).reindex(idxW) for t in tks], axis=1)
    RET[name] = L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
add("JP3", ["5801.T", "5802.T", "5803.T"]); add("KR", ["001440.KS", "000500.KS", "229640.KS", "006260.KS"])
add("IN", ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS"])
x = SIG["Americas (candidate)"]
def leg(sig, inst): return cs.pnl(sig, inst)[0]
P = pd.DataFrame({k: leg(x, k) for k in ["JP3", "KR", "IN"]}, index=idxW)
live = (P != 0).any(axis=1); P = P[live.cumsum() > 0]   # from the first traded week
def sr(r): r = np.asarray(r); r = r[~np.isnan(r)]; return r.mean() / r.std() * np.sqrt(52) if len(r) > 20 and r.std() > 0 else np.nan
say(f"[data] {len(P)} weeks from {P.index[0]:%Y-%m-%d}; leg Sharpe JP {sr(P.JP3):.2f}, KR {sr(P.KR):.2f}, IN {sr(P.IN):.2f}")
GRID = [np.array(w) / 10 for w in itertools.product(range(11), repeat=3) if sum(w) == 10]
def lw_cov(X):
    X = X - X.mean(0); n, p = X.shape; S = X.T @ X / n; mu = np.trace(S) / p; F = mu * np.eye(p)
    d2 = ((S - F) ** 2).sum(); b2 = min(d2, sum(((np.outer(r, r) - S) ** 2).sum() for r in X) / n ** 2); return (b2 / d2) * F + (1 - b2 / d2) * S
def weights(Ptr, method):
    X = Ptr.values
    if method == "EW": return np.ones(3) / 3
    if method == "InvVol": v = 1 / X.std(0); return v / v.sum()
    if method == "MinVar":
        C = lw_cov(X); w = np.linalg.solve(C, np.ones(3)); w = np.clip(w, 0, None); return w / w.sum()
    m = X.mean(0)
    if method == "MaxSR shrunk": m = 0.5 * m + 0.5 * m.mean()
    C = lw_cov(X) if method == "MaxSR shrunk" else np.cov(X.T)
    s = [(w @ m) / np.sqrt(w @ C @ w) for w in GRID]; return GRID[int(np.argmax(s))]
METH = ["EW", "InvVol", "MinVar", "MaxSR grid", "MaxSR shrunk"]
OOS = {m: pd.Series(np.nan, index=P.index) for m in METH}; WTS = {m: [] for m in METH}
for y in range(2017, 2027):
    tr, te = P.index.year < y, P.index.year == y
    for m in METH:
        w = weights(P[tr], m); WTS[m].append((y, w)); OOS[m][te] = P[te].values @ w
say("\n== Walk-forward (weights set each January on past data only), 2017-2026")
rng = np.random.default_rng(3)
def boot_idx(n, L=8):
    idx = []; i = rng.integers(n)
    while len(idx) < n:
        idx.append(i); i = rng.integers(n) if rng.random() < 1 / L else (i + 1) % n
    return np.array(idx)
ew = OOS["EW"].dropna().values; B = [boot_idx(len(ew)) for _ in range(2000)]
for m in METH:
    o = OOS[m].dropna().values; d = np.array([sr(o[b]) - sr(ew[b]) for b in B])
    wl = " ".join(f"{y}:{'/'.join(f'{v:.2f}' for v in w)}" for y, w in WTS[m][::3])
    say(f"  {m:13s} OOS Sharpe {sr(o):.2f} | minus EW {sr(o) - sr(ew):+.2f}, 90% bootstrap CI [{np.percentile(d, 5):+.2f}, {np.percentile(d, 95):+.2f}], P(better than EW) {np.mean(d > 0):.2f} | weights JP/KR/IN {wl}")
# --- in-sample grid, deflated Sharpe, PBO
say("\n== In-sample grid of 66 weightings (step 0.1)")
G = np.array([P.values @ w for w in GRID]).T; srs = np.array([sr(G[:, j]) for j in range(G.shape[1])])
b = int(np.argmax(srs)); say(f"  best in sample: JP/KR/IN {GRID[b]} Sharpe {srs[b]:.2f}; EW Sharpe {sr(P.values @ (np.ones(3) / 3)):.2f}; median of grid {np.median(srs):.2f}; share of grid > 1.5: {np.mean(srs > 1.5):.0%}")
r = G[:, b]; T = len(r); srw = r.mean() / r.std(); g3, g4 = skew(r), kurtosis(r, fisher=False)
N_eff = 1 + (len(GRID) - 1) * (1 - np.corrcoef(G.T)[np.triu_indices(len(GRID), 1)].mean())
emax = lambda N: np.std(srs / np.sqrt(52), ddof=1) * ((1 - 0.5772) * norm.ppf(1 - 1 / N) + 0.5772 * norm.ppf(1 - 1 / (N * np.e)))
for N, lbl in [(len(GRID), "66 trials"), (N_eff, f"effective trials {N_eff:.1f}")]:
    z = (srw - emax(N)) * np.sqrt(T - 1) / np.sqrt(1 - g3 * srw + (g4 - 1) / 4 * srw ** 2); say(f"  deflated Sharpe probability of the best weighting ({lbl}): {norm.cdf(z):.3f}")
S_ = 16; blocks = np.array_split(np.arange(T), S_); Bm = np.array([[G[bl, j].mean() for j in range(G.shape[1])] for bl in blocks]); Bs = np.array([[G[bl, j].std() for j in range(G.shape[1])] for bl in blocks])
logits = []; deg = []
for comb in itertools.combinations(range(S_), S_ // 2):
    trn = list(comb); tst = [i for i in range(S_) if i not in comb]
    s_tr = Bm[trn].mean(0) / np.sqrt((Bs[trn] ** 2).mean(0)); s_te = Bm[tst].mean(0) / np.sqrt((Bs[tst] ** 2).mean(0))
    j = int(np.argmax(s_tr)); rk = (s_te < s_te[j]).mean() + 0.5 / len(s_te); logits.append(np.log(rk / (1 - rk))); deg.append(s_te[j] - np.median(s_te))
logits = np.array(logits); say(f"  probability of backtest overfitting (CSCV, 16 blocks, 12,870 splits): {np.mean(logits <= 0):.2f}; the in-sample best is above the median weighting out of sample in {np.mean(np.array(deg) > 0):.0%} of splits")
# --- country-selection placebo
say("\n== Country selection paid for: Japan + best two of the other nine countries, on time-shifted signals")
OTHERS = ["basket Korea", "basket Taiwan", "basket China", "basket India", "basket Europe", "basket South Africa", "basket USA", "basket Indonesia", "basket Greece (Cenergy)"]
RET["basket Korea"] = RET["KR"]; RET["basket India"] = RET["IN"]
def best_combo(sig):
    legs = {k: leg(sig, k) for k in OTHERS}; jp = leg(sig, "JP3")
    s = {k: sr(v[v != 0]) for k, v in legs.items()}; top = sorted(s, key=lambda k: -np.nan_to_num(s[k], nan=-9))[:2]
    return sr((jp + legs[top[0]] + legs[top[1]]) / 3), top
real, top = best_combo(x); actual = sr(P.values @ (np.ones(3) / 3))
say(f"  real signal: best two picked in sample = {top}, portfolio Sharpe {real:.2f} (Japan+Korea+India EW {actual:.2f})")
rng2 = np.random.default_rng(17); PL = []
for sh in [int(rng2.integers(52, 400)) for _ in range(300)]:
    PL.append(best_combo(pd.Series(np.roll(x.values, sh), index=x.index))[0])
PL = np.array(PL); say(f"  300 placebos: median {np.nanmedian(PL):.2f}, 95th pct {np.nanpercentile(PL, 95):.2f}, max {np.nanmax(PL):.2f}; share >= real (same procedure) {np.nanmean(PL >= real):.3f}")
open(cs.OUTC + "cable_weights_summary.txt", "w").write("\n".join(lines) + "\n")
