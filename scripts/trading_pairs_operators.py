"""Second family of the pairs search: each listed operator's own smelters -> its shares minus its home index.

Signal: capacity-weighted running share of the operator's smelters (weekly status of the S-NPP index),
same transforms, positions, holding, sizing, costs and timing as trading_pairs_search.py.
Controls: share > 0, best, walk-forward (10 best each January from 2016) against 1,000 time-shift placebos."""
import os, sys, importlib.util, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ps", os.path.join(HERE, "trading_pairs_search.py")); ps = importlib.util.module_from_spec(spec)
sys.argv = [sys.argv[0]]; spec.loader.exec_module(ps)
lines = []
def say(s): print(s, flush=True); lines.append(s)
OPS = {"KGH.WA": ["PL-GLOGOW", "PL-LEGNICA"], "NDA.DE": ["DE-HAMBURG", "BG-PIRDOP"], "SCCO": ["PE-ILO"], "5711.T": ["JP-ONAHAMA", "ID-GRESIK"],
       "5713.T": ["JP-TOYO"], "5020.T": ["JP-SAGANOSEKI"], "006260.KS": ["KR-ONSAN"], "600362.SS": ["CN-GUIXI", "CN-HEDING"],
       "0358.HK": ["CN-GUIXI", "CN-HEDING"], "000630.SZ": ["CN-JINGUAN", "CN-JINLONG", "CN-CHIFENG-JT"], "000878.SZ": ["CN-CHIFENG-YJ", "CN-SOUTHEAST"],
       "0661.HK": ["CN-DAYE"], "HINDALCO.NS": ["IN-DAHEJ"], "FCX": ["ID-GRESIK", "ID-MANYAR"], "IVN.TO": ["CD-KAMOA"], "2899.HK": ["CD-KAMOA"]}
st, k = ps.st, ps.k
OPSIG = {}
for tk, sites_ in OPS.items():
    g = k[k.site_id.isin(sites_)].groupby("week_end")[["run", "cap"]].sum(); tot = st[st.site_id.isin(sites_)].groupby("week_end").cap.sum()
    OPSIG[tk] = (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index))
def zops(shift=0):
    cols = {}
    for tk, x in OPSIG.items():
        if shift: x = pd.Series(np.roll(x.values, shift), index=x.index)
        for tn, z in ps.transforms(x).items():
            for sm in [1, 4]:
                zz = z.rolling(sm, min_periods=1).mean() if sm > 1 else z
                cols[(tk, tn, sm)] = ps.T.to_trade_dates(zz, 1).reindex(ps.idxW)
    return pd.DataFrame(cols)
def run(Z):
    """Own-signal only: every column is traded on its own operator's shares."""
    rows, pn = [], {}
    for j, (tk, tn, sm) in enumerate(Z.columns):
        for pos, hold, dr in ps.COMBOS:
            p = ps.pnl_block(ps.raw_of(Z.values[:, [j]], pos, hold), tk, dr)[:, 0]
            key = (tk, tn, sm, pos, hold, dr); pn[key] = p
            rows.append((*key, ps.shs(p), ps.shs(p[ps.idxW < "2020"]), ps.shs(p[ps.idxW >= "2020"])))
    R = pd.DataFrame(rows, columns=["ticker", "transform", "smooth", "position", "hold", "direction", "sharpe_all", "sharpe_h1", "sharpe_h2"]).dropna(subset=["sharpe_all"])
    keys = list(pn); P = np.stack([pn[q] for q in keys], 1); oos = np.zeros(len(ps.idxW))
    for y in range(2016, 2027):
        tr = ps.idxW.year < y; te = ps.idxW.year == y
        sr = np.array([ps.shs(P[tr, i]) for i in range(P.shape[1])]); sr = np.where(np.isnan(sr), -9, sr)
        oos[te] = P[te][:, np.argsort(-sr)[:10]].mean(1)
    wf = ps.shs(pd.Series(oos, index=ps.idxW)[ps.idxW.year >= 2016].values)
    return R, dict(n=len(R), share_pos=float(np.mean(R.sharpe_all > 0)), best=float(R.sharpe_all.max()),
                   top1=float(R.sharpe_all.nlargest(max(1, len(R) // 100)).mean()), wf=float(wf))
R, real = run(zops())
R.to_csv(ps.OUTP + "operators_results.csv", index=False)
say(f"[operators] {real}")
say("[operators] best 10:\n" + R.nlargest(10, "sharpe_all").round(2).to_string(index=False))
say("[operators] best by ticker: " + ", ".join(f"{t} {v:.2f}" for t, v in R.groupby("ticker").sharpe_all.max().sort_values(ascending=False).items()))
rng = np.random.default_rng(41); NPL = int(os.environ.get("N_PLACEBO", 300))
from multiprocessing import Pool
def one(sh): return run(zops(sh))[1]
with Pool(4) as pool: PL = pd.DataFrame(list(pool.imap_unordered(one, [int(rng.integers(52, 400)) for _ in range(NPL)])))
PL.to_csv(ps.OUTP + "operators_placebo.csv", index=False)
for kk in ["share_pos", "top1", "best", "wf"]:
    say(f"[placebo operators] {kk}: real {real[kk]:+.3f}, placebo median {PL[kk].median():+.3f}, share >= real {np.mean(PL[kk] >= real[kk]):.3f}")
open(ps.OUTP + "operators_summary.txt", "w").write("\n".join(lines) + "\n")
