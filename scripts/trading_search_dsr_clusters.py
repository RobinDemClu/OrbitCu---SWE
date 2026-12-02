"""Deflated Sharpe of the 2013-2026 search with the number of trials counted by families of strategies.

The plain deflated Sharpe (Bailey and Lopez de Prado 2014) treats the 18,432 strategies as independent.
Lopez de Prado and Lewis (2019, "Detection of false investment strategies using unsupervised learning
methods") count instead the number of clusters of strategies with correlated returns, and use the spread
of the cluster Sharpe ratios. Here: weekly net P&L of every strategy (2013-2026, the same run as
trading_search_2013_2026.py), standardised; clusters by Ward linkage on these vectors (a proxy for the
correlation distance), number of clusters chosen by the mean silhouette; each cluster's return is the
equal-weight mean of its members. Also reported: the effective number of independent strategies from the
eigenvalues of their correlation matrix (participation ratio)."""
import os, sys, numpy as np, pandas as pd
from scipy.cluster.hierarchy import linkage, fcluster
from scipy.stats import norm, skew, kurtosis
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "trading_search_2013_2026.py")).read()
exec(compile(src.split("# ------------------------------------------------------------------ placebo")[0], "search_prefix", "exec"))
lines = []
def say(s): print(s, flush=True); lines.append(s)
rr = run_all(Z0)
cols, keys = [], []
for key, (pnl, names) in rr.items():
    for j, nm in enumerate(names): cols.append(pnl[:, j]); keys.append((*nm, *key))
P = np.array(cols)[:, M_ALL]                       # strategies x weeks
ok = P.std(1) > 0; P, keys = P[ok], [k for k, o in zip(keys, ok) if o]
X = (P - P.mean(1, keepdims=True)) / P.std(1, keepdims=True)
Xn = X / np.linalg.norm(X, axis=1, keepdims=True)
G = Xn.T @ Xn; ev = np.clip(np.linalg.eigvalsh(G), 0, None)   # same non-zero eigenvalues as the correlation matrix
neff = ev.sum() ** 2 / (ev ** 2).sum(); n90 = int(np.searchsorted(np.cumsum(np.sort(ev)[::-1]) / ev.sum(), 0.9) + 1)
say(f"[trials] {len(keys)} strategies; effective number from eigenvalues (participation ratio) {neff:.0f}; components for 90 % of variance {n90}")
# Ward on the top components (keeps the distances, much faster)
w, V = np.linalg.eigh(G); idx = np.argsort(w)[::-1][:200]
Y = Xn @ V[:, idx]
L = linkage(Y, "ward")
rng = np.random.default_rng(0); samp = rng.choice(len(Y), 4000, replace=False)
Ys = Y[samp]; q = (Ys ** 2).sum(1); D = np.sqrt(np.maximum(q[:, None] + q[None, :] - 2 * Ys @ Ys.T, 0))
def silhouette(lab):
    lab = lab[samp]; s = []
    for i in range(len(samp)):
        same = lab == lab[i]; same[i] = False
        if same.sum() == 0: s.append(0); continue
        a = D[i, same].mean(); b = min(D[i, lab == c].mean() for c in np.unique(lab) if c != lab[i])
        s.append((b - a) / max(a, b))
    return np.mean(s)
best = None
for K in [5, 10, 20, 40, 80, 160, 320, 640, 1280]:
    lab = fcluster(L, K, "maxclust"); sc = silhouette(lab); say(f"[clusters] K {K}: mean silhouette {sc:.3f}")
    if best is None or sc > best[1]: best = (K, sc, lab)
K, sc, lab = best
CR = np.array([P[lab == c].mean(0) for c in np.unique(lab)])
csr = CR.mean(1) / CR.std(1)                       # weekly Sharpe of each cluster
names = ["signal", "transform", "smooth", "instrument", "position", "hold", "direction"]
kd = pd.DataFrame(keys, columns=names); sr_all = P.mean(1) / P.std(1)
ib = int(np.argmax(np.where(np.isnan(sr_all), -9, sr_all))); x = P[ib]; srw = sr_all[ib]; n = len(x)
def dsr(N, var):
    emax = np.sqrt(var) * ((1 - 0.5772) * norm.ppf(1 - 1 / N) + 0.5772 * norm.ppf(1 - 1 / (N * np.e)))
    return norm.cdf((srw - emax) * np.sqrt(n - 1) / np.sqrt(1 - skew(x) * srw + (kurtosis(x, fisher=False) - 1) / 4 * srw ** 2))
say(f"[best] {tuple(kd.iloc[ib])} Sharpe {srw*np.sqrt(52):.2f}; its cluster has {np.sum(lab == lab[ib])} strategies")
say(f"[dsr] trials counted as independent strategies (N {len(keys)}, spread of all Sharpes): {dsr(len(keys), np.var(sr_all)):.2f}")
say(f"[dsr] trials counted by clusters (N {K}, spread of cluster Sharpes, Lopez de Prado and Lewis 2019): {dsr(K, np.var(csr)):.2f}")
say(f"[dsr] trials = effective number from eigenvalues (N {neff:.0f}, spread of all Sharpes): {dsr(neff, np.var(sr_all)):.2f}")
open(OUT + "search_2013_2026_dsr_clusters.txt", "w").write("\n".join(lines) + "\n")
