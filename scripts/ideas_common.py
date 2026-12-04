"""Shared base for the exploratory tests of the five improvement ideas (4 Dec 2026) on the three-country
cable-maker portfolio (Japan, Korea, India). Reproduces the frozen rule exactly as in cable_quant_stats.py
(signal = running share of Chuquicamata, Caletones and Ilo; chg8, smooth 4, sign, hold 8, 10 % vol target,
4 bp, Friday closes) and exposes run()/port() with hooks for alternative positions, hedges and signals.
Exploratory only: the frozen rule, the report and the quant note are not changed.
Usage: imported by ideas_*.py; needs CABLE_WORK (folder with new_weekly_status.csv, default the shared data)."""
import os, sys, importlib.util, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("CABLE_WORK", "/mnt/project-files/data/trading/cable_search")
_argv = sys.argv; sys.argv = [sys.argv[0]]
spec = importlib.util.spec_from_file_location("cs", os.path.join(HERE, "cable_search.py")); cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
sys.argv = _argv
ps, T, idxW, SIG, RET = cs.ps, cs.T, cs.idxW, cs.SIG, cs.RET
OUT = cs.ps.D + "trading/ideas_2026-12-04/"; os.makedirs(OUT, exist_ok=True)
LEGS = {"JP": ["5801.T", "5802.T", "5803.T"], "KR": ["001440.KS", "000500.KS", "229640.KS", "006260.KS"],
        "IN": ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS"]}
def leg(tks, hedge=None):
    """Equal-weight basket of stocks minus a hedge return series (default: each stock's home index)."""
    cols = []
    for t in tks:
        h = cs.fwd(cs.home(t)) if hedge is None else hedge
        cols.append((cs.fwd(t) - h).loc["2013-01-01":].clip(-.5, .5).reindex(idxW))
    L = pd.concat(cols, axis=1); return L.mean(axis=1).where(L.notna().sum(axis=1) >= min(2, len(tks)))
for k, v in LEGS.items(): RET[k] = leg(v)
x0 = SIG["Americas (candidate)"]
def zscore(x, tr="chg8", sm=4):
    z = ps.transforms(x)[tr]; return z.rolling(sm, min_periods=1).mean() if sm > 1 else z
def run(x, inst, tr="chg8", sm=4, hold=8, delay=1, cost=4e-4, posfn=np.sign, r=None, z=None):
    """posfn maps the (trade-dated) z array to a raw position in [-1, 1]; np.sign is the frozen rule."""
    z = zscore(x, tr, sm) if z is None else z
    zt = T.to_trade_dates(z, delay).reindex(idxW).values
    raw = np.where(np.isnan(zt), np.nan, posfn(zt)); raw = pd.Series(raw).rolling(hold, min_periods=1).mean().values if hold > 1 else raw
    r = RET[inst] if r is None else r; vol = T.past_vol(r).values
    w = np.nan_to_num(np.clip(np.nan_to_num(raw) * (0.10 / vol), -1, 1)); w[~r.notna().values] = 0
    p = w * r.fillna(0).values - cost * np.abs(np.diff(w, prepend=0))
    return pd.Series(p, index=idxW), pd.Series(w, index=idxW)
def port(x=None, legs=("JP", "KR", "IN"), rets=None, **kw):
    x = x0 if x is None else x; rets = rets or {}
    out = {k: run(x, k, r=rets.get(k), **kw) for k in legs}
    P = pd.DataFrame({k: v[0] for k, v in out.items()}); W = pd.DataFrame({k: v[1] for k, v in out.items()})
    P["EW"] = P[list(legs)].mean(axis=1); return P, W
P0, W0 = port()
START = P0.index[(W0 != 0).any(axis=1).values.argmax()]
END = P0.index[(W0.abs().sum(axis=1).gt(0) | P0.EW.ne(0)).values].max()
WIN = P0.loc[START:END].index
def sr(r):
    r = np.asarray(r, float); r = r[~np.isnan(r)]
    return r.mean() / r.std() * np.sqrt(52) if len(r) > 20 and r.std() > 0 else np.nan
def nw_t(r, L=8):
    r = np.asarray(r, float); r = r[~np.isnan(r)]; n = len(r); e = r - r.mean(); g0 = e @ e / n
    s = g0 + 2 * sum((1 - l / (L + 1)) * (e[l:] @ e[:-l] / n) for l in range(1, L + 1)); return r.mean() / np.sqrt(s / n)
def mdd(r): c = np.cumsum(np.nan_to_num(r)); return (c - np.maximum.accumulate(c)).min()
def stats(P, cols=("JP", "KR", "IN", "EW")):
    P = P.loc[WIN]; return {c: sr(P[c]) for c in cols if c in P}
def fmt(d): return "  ".join(f"{k} {v:5.2f}" for k, v in d.items())
def placebo(fn, n=300, seed=29):
    """Joint time-shift placebo of the whole signal (52-520 weeks), as in cable_quant_stats.py; fn(x) -> EW Sharpe."""
    g = np.random.default_rng(seed)
    return np.array([fn(pd.Series(np.roll(x0.values, int(g.integers(52, 520))), index=x0.index)) for _ in range(n)])
class Log:
    def __init__(self, name): self.name, self.lines = name, []
    def __call__(self, s=""): print(s, flush=True); self.lines.append(str(s))
    def save(self): open(OUT + self.name, "w").write("\n".join(self.lines) + "\n")
# ------------------------------------------------------------ extra weekly price files (labels already on the correct Monday)
_ETF = pd.read_csv(ps.D + "trading/etf_search/yahoo_etf_weekly_logret.csv", parse_dates=["week_monday"]).set_index("week_monday")
def fwd_any(tk):
    """Friday-to-Friday simple return of the week after Monday m, from the cable/pairs files or the ETF file."""
    if tk in cs.LR: return cs.fwd(tk)
    return (np.exp(_ETF[tk]) - 1).shift(-1).reindex(idxW)
