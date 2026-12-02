"""Copper-dependent ETFs (Asian and emerging countries, thematic industry ETFs) combined with the cable-maker
strategy. Exploratory, not in the report (2 Dec 2026).

Signal: running share of the three Chile/Peru smelters Chuquicamata, Caletones and Ilo (Kamoa removed).
Rule fixed in advance, identical to the cable-maker portfolio: 8-week change of the share, smoothed over 4 weeks,
position = sign, held 8 weeks (overlapping), traded 8 days after the week end, 10 % vol target on 26 weeks,
4 bp costs; long the copper-dependent asset against its benchmark when the share rises.

Price timing. Yahoo weekly bars are stamped with the start of the week (Sunday or Monday, local time). The weekly
files of trading_pairs_search.py and cable_search.py label each week with the Monday BEFORE the bar, i.e. one week
early, so that fwd() there earns the return of week m+14 instead of m+7 (one extra week of delay, no look-ahead).
The loaders of trading_pairs_search.py and cable_search.py now put every series on the correct Monday (file label + 7 days); the base portfolio is shown both ways.

Families (all pre-registered before any result was seen; 51 single pairs):
  F1 local sector ETF minus local broad ETF (Japan TOPIX-17, Korea KODEX/TIGER, India Nippon ETFs, China, HK)
  F2 US-listed thematic ETF minus ACWI (grid, copper miners, batteries, clean energy, solar, infrastructure, EV)
  F3 country ETF minus ACWI (Japan, Korea, India, Taiwan, China, Hong Kong, Indonesia, Chile, Peru, Asia, EM)
  F4 cable-maker baskets hedged with the local broad ETF instead of the index
Combinations: base (JP/KR/IN cable makers, equal weight), the closest sector ETF per country (Japan Steel &
Nonferrous 1623.T, Korea Steels & Materials 139240.KS, India Infrastructure INFRABEES.NS), base + those ETFs,
and a walk-forward choice of the 3 best ETF pairs each January from 2017 (past data only).
Controls: 300 rotation placebos of the signal (52-400 weeks) per pair; family maximum against the placebo maximum;
walk-forward against walk-forward on placebos; deflated Sharpe with the number of trials. Sharpe = all weeks.
Usage: CABLE_WORK=/mnt/project-files/data/trading/cable_search python etf_search.py"""
import os, warnings, importlib.util, numpy as np, pandas as pd
warnings.filterwarnings("ignore")
from scipy.stats import norm, skew, kurtosis
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("cs", os.path.join(HERE, "cable_search.py")); cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
ps, T, idxW = cs.ps, cs.T, cs.idxW
OUT = ps.D + "trading/etf_search/"; os.makedirs(OUT, exist_ok=True); lines = []
def say(s=""): print(s, flush=True); lines.append(s)
NPL = int(os.environ.get("N_PLACEBO", 300))

# ------------------------------------------------------------ prices, all on the correct Monday
full = pd.date_range("2012-01-02", "2026-11-23", freq="W-MON")
FIX = cs.LR.reindex(full)  # cable_search now applies the +7-day label fix itself
OLDLR = cs.LR.copy(); OLDLR.index = OLDLR.index - pd.Timedelta(days=7); OLDLR = OLDLR.reindex(full)  # the earlier labels, for comparison
ETF = pd.read_csv(OUT + "yahoo_etf_weekly_logret.csv", parse_dates=["week_monday"]).set_index("week_monday").reindex(full)
LRF = FIX.join(ETF.drop(columns=[c for c in ETF if c in FIX]), how="left")
def fwd(lr, tk): return (np.exp(lr[tk]) - 1).shift(-1).reindex(idxW)
def spread(a, b, lr=LRF):
    if isinstance(a, list):
        L = pd.concat([fwd(lr, t) - fwd(lr, b if isinstance(b, str) else cs.home(t)) for t in a], axis=1)
        r = L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
    else:
        r = fwd(lr, a) - fwd(lr, b)
    return r.loc["2013-01-01":].clip(-.5, .5).reindex(idxW)
X = cs.share(ids=["CL-CHUQUI", "CL-CALETONES", "PE-ILO"])

def run(x, r, cost=4e-4):
    z = ps.transforms(x)["chg8"].rolling(4, min_periods=1).mean()
    zt = T.to_trade_dates(z, 1).reindex(idxW).values
    raw = np.where(np.isnan(zt), np.nan, np.sign(zt)); raw = pd.Series(raw).rolling(8, min_periods=1).mean().values
    vol = T.past_vol(r).values
    w = np.nan_to_num(np.clip(np.nan_to_num(raw) * (0.10 / vol), -1, 1)); w[~r.notna().values] = 0
    return w * r.fillna(0).values - cost * np.abs(np.diff(w, prepend=0)), w
def span(w, r):
    ok = (w != 0)
    if not ok.any(): return slice(0, 0)
    last = np.where(r.notna().values)[0].max(); return slice(int(np.argmax(ok)), last + 1)
def sr(p):
    p = np.asarray(p, float); p = p[~np.isnan(p)]
    return p.mean() / p.std() * np.sqrt(52) if len(p) > 52 and p.std() > 0 else np.nan
def sr_all(p, w, r): return sr(p[span(w, r)])
def n_pos(w): s = np.sign(np.round(w, 6)); return int(((s != 0) & (s != np.roll(s, 1))).sum())
rng = np.random.default_rng(7); SH = [int(rng.integers(52, 400)) for _ in range(NPL)]
def roll(x, sh): return pd.Series(np.roll(x.values, sh), index=x.index)
XP = [roll(X, sh) for sh in SH]

# ------------------------------------------------------------ instruments
JP3, KR4, IN5 = ["5801.T", "5802.T", "5803.T"], ["001440.KS", "000500.KS", "229640.KS", "006260.KS"], ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS"]
NAMES = {"1623.T": "JP Steel & Nonferrous", "1625.T": "JP Electric & Precision", "1624.T": "JP Machinery", "1619.T": "JP Construction & Materials",
         "1622.T": "JP Autos & Transport eq.", "1627.T": "JP Electric Power & Gas", "117680.KS": "KR Steels", "139240.KS": "KR Steels & Materials",
         "102960.KS": "KR Shipbuilding", "139230.KS": "KR Heavy Industry", "117700.KS": "KR Construction", "139220.KS": "KR Construction & Machinery",
         "091180.KS": "KR Autos", "091160.KS": "KR Semiconductors", "117460.KS": "KR Energy & Chemicals", "305720.KS": "KR Secondary battery",
         "INFRABEES.NS": "IN Infrastructure", "CPSEETF.NS": "IN Public-sector cos", "AUTOBEES.NS": "IN Autos", "512400.SS": "CN Non-ferrous metals",
         "515030.SS": "CN New-energy vehicles", "515790.SS": "CN Photovoltaic", "159611.SZ": "CN Electric power", "516970.SS": "CN Infrastructure",
         "159745.SZ": "CN Building materials", "2845.HK": "HK China EV & battery", "GRID": "Smart grid", "COPX": "Copper miners", "LIT": "Lithium & battery",
         "ICLN": "Clean energy", "TAN": "Solar", "PAVE": "US infrastructure", "IFRA": "US infrastructure (iShares)", "DRIV": "EV & autonomous",
         "KARS": "EV & future mobility", "CNRG": "Grid innovation", "EWJ": "Japan", "EWY": "South Korea", "INDA": "India", "EWT": "Taiwan", "MCHI": "China",
         "FXI": "China large caps", "EWH": "Hong Kong", "EIDO": "Indonesia", "ECH": "Chile", "EPU": "Peru", "AAXJ": "Asia ex Japan", "EEM": "Emerging markets"}
BENCH = {".T": "1306.T", ".KS": "069500.KS", ".NS": "NIFTYBEES.NS", ".SS": "510300.SS", ".SZ": "510300.SS", ".HK": "FXI"}
F = {"F1 local sector ETF": [t for t in NAMES if "." in t], "F2 US thematic ETF": ["GRID", "COPX", "LIT", "ICLN", "TAN", "PAVE", "IFRA", "DRIV", "KARS", "CNRG"],
     "F3 country ETF": ["EWJ", "EWY", "INDA", "EWT", "MCHI", "FXI", "EWH", "EIDO", "ECH", "EPU", "AAXJ", "EEM"]}
RET = {}
for t in F["F1 local sector ETF"]: RET[t] = spread(t, BENCH["." + t.split(".")[1]])
for t in F["F2 US thematic ETF"] + F["F3 country ETF"]: RET[t] = spread(t, "ACWI")
F["F4 cable baskets, ETF hedge"] = ["JP3/1306", "KR4/069500", "IN5/NIFTYBEES"]
RET["JP3/1306"], RET["KR4/069500"], RET["IN5/NIFTYBEES"] = spread(JP3, "1306.T"), spread(KR4, "069500.KS"), spread(IN5, "NIFTYBEES.NS")
NAMES.update({"JP3/1306": "JP cable makers vs TOPIX ETF", "KR4/069500": "KR cable makers vs KODEX 200", "IN5/NIFTYBEES": "IN cable makers vs Nifty ETF"})
BASE = {"JP": spread(JP3, None), "KR": spread(KR4, None), "IN": spread(IN5, None)}
BASE_OLD = {"JP": spread(JP3, None, OLDLR), "KR": spread(KR4, None, OLDLR), "IN": spread(IN5, None, OLDLR)}
ALL = [t for f in F.values() for t in f]

# ------------------------------------------------------------ 1. base portfolio, both timings
def port(rets, x=X):
    P = {}; Wd = {}
    for k, r in rets.items(): P[k], Wd[k] = run(x, r)
    P = pd.DataFrame(P, index=idxW); Wd = pd.DataFrame(Wd, index=idxW)
    st = int(np.argmax((Wd != 0).any(axis=1).values)); last = max(np.where(r.notna().values)[0].max() for r in rets.values())
    return P.iloc[st:last + 1], Wd.iloc[st:last + 1]
say("== 1. Base portfolio (Japan, Korea, India cable makers vs home index), signal without Kamoa")
for lab, b in [("weekly labels as in earlier work (one extra week of delay)", BASE_OLD), ("correct weekly labels", BASE)]:
    P, Wd = port(b); ew = P.mean(axis=1)
    say(f"  {lab}: EW Sharpe {sr(ew):.2f} | JP {sr(P.JP):.2f}  KR {sr(P.KR):.2f}  IN {sr(P.IN):.2f} | {len(P)} weeks from {P.index[0]:%Y-%m}")
P0, W0 = port(BASE); EW0 = P0.mean(axis=1)

# ------------------------------------------------------------ 2. every ETF pair
say("\n== 2. Each ETF pair with the fixed rule (Sharpe all weeks; placebo p = share of 300 rotated signals doing as well)")
rows = []; PNL = {}
for fam, tks in F.items():
    for t in tks:
        r = RET[t]; p, w = run(X, r); s = sr_all(p, w, r); sl = span(w, r); PNL[t] = pd.Series(p, index=idxW)
        pl = np.array([sr_all(*run(xp, r), r) for xp in XP])
        sub = pd.Series(p, index=idxW).iloc[sl]; mid = sub.index[len(sub) // 2] if len(sub) else None
        m = (p != 0) & (EW0.reindex(idxW).fillna(0).values != 0)
        rows.append(dict(family=fam, ticker=t, name=NAMES.get(t, t), sharpe=s, placebo_p=float(np.nanmean(pl >= s)) if not np.isnan(s) else np.nan,
                         placebo_median=float(np.nanmedian(pl)), half1=sr(sub[:mid].values) if mid is not None else np.nan, half2=sr(sub[mid:].values) if mid is not None else np.nan,
                         corr_base=float(np.corrcoef(p[m], EW0.reindex(idxW).values[m])[0, 1]) if m.sum() > 30 else np.nan,
                         positions=n_pos(w), start=str(idxW[sl.start].date()) if sl.stop else "", years=(sl.stop - sl.start) / 52 if sl.stop else 0))
        rows[-1]["_pl"] = pl
R = pd.DataFrame(rows); PL = np.vstack(R.pop("_pl").values)
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200)
for fam in F:
    say(f"\n[{fam}]\n" + R[R.family == fam].drop(columns="family").round(2).sort_values("sharpe", ascending=False).to_string(index=False))
R.to_csv(OUT + "etf_pairs_results.csv", index=False)

# ------------------------------------------------------------ 3. family-level controls
say("\n== 3. Family controls (same rotation applied to every pair, so cross-correlation is kept)")
ok = ~np.isnan(R.sharpe.values)
for lab, msk in [("all 51 pairs", ok)] + [(f, ok & (R.family == f).values) for f in F]:
    real = np.nanmax(R.sharpe.values[msk]); plm = np.nanmax(PL[msk], axis=0)
    pos = np.mean(R.sharpe.values[msk] > 0); plpos = np.nanmean(PL[msk] > 0, axis=0)
    say(f"  {lab:30s}: best {real:.2f} ({R.ticker.values[msk][np.nanargmax(R.sharpe.values[msk])]}), placebo best median {np.median(plm):.2f}, p {np.mean(plm >= real):.3f} | "
        f"share > 0: {pos:.0%} vs placebo median {np.median(plpos):.0%} (p {np.mean(plpos >= pos):.3f}) | mean Sharpe {np.nanmean(R.sharpe.values[msk]):.2f} vs placebo {np.median(np.nanmean(PL[msk], axis=0)):.2f} (p {np.mean(np.nanmean(PL[msk], axis=0) >= np.nanmean(R.sharpe.values[msk])):.3f})")
# deflated Sharpe of the best pair (Bailey & Lopez de Prado 2014), N = 51 trials
best = R.loc[R.sharpe.idxmax()]; pb = PNL[best.ticker].values; rb = RET[best.ticker]; pb = pb[span(run(X, rb)[1], rb)]
V = np.nanvar(R.sharpe.values / np.sqrt(52)); N = int(ok.sum()); g = 0.5772
sr0 = np.sqrt(V) * ((1 - g) * norm.ppf(1 - 1 / N) + g * norm.ppf(1 - 1 / (N * np.e)))
s_w = pb.mean() / pb.std(); g3, g4 = skew(pb), kurtosis(pb, fisher=False)
dsr = norm.cdf((s_w - sr0) * np.sqrt(len(pb) - 1) / np.sqrt(1 - g3 * s_w + (g4 - 1) / 4 * s_w ** 2))
say(f"  deflated Sharpe of the best pair {best.ticker} ({best.sharpe:.2f}) with N={N} trials: {dsr:.2f}")

# ------------------------------------------------------------ 4. combinations with the cable-maker portfolio
say("\n== 4. Combinations with the cable-maker portfolio (equal weight across legs)")
CLOSE = {"JP": "1623.T", "KR": "139240.KS", "IN": "INFRABEES.NS"}
def combo_stats(legs, lab, xs=None):
    P, Wd = port(legs); ew = P.mean(axis=1)
    pl = []
    for xp in XP[:200]:
        Pp, _ = port(legs, xp); pl.append(sr(Pp.mean(axis=1).values))
    pl = np.array(pl); h = len(ew) // 2
    say(f"  {lab:46s} Sharpe {sr(ew):.2f} (halves {sr(ew[:h]):.2f}/{sr(ew[h:]):.2f}, last 5y {sr(ew.loc['2021-12-01':]):.2f}) placebo p {np.mean(pl >= sr(ew)):.3f} | "
        f"{ew.mean()*5200:.1f}%/yr at {ew.std()*np.sqrt(52)*100:.1f}% vol, worst fall {(ew.cumsum()-ew.cumsum().cummax()).min()*100:.1f}%")
    return ew
EWb = combo_stats(BASE, "base: JP+KR+IN cable makers")
EWe = combo_stats({k: RET[v] for k, v in CLOSE.items()}, "closest sector ETF per country only")
EWc = combo_stats({**BASE, **{k + "_etf": RET[v] for k, v in CLOSE.items()}}, "base + closest sector ETFs (6 legs)")
EWh = combo_stats({"JP": RET["JP3/1306"], "KR": RET["KR4/069500"], "IN": RET["IN5/NIFTYBEES"]}, "base hedged with local broad ETFs")
EWj = combo_stats({"JP": BASE["JP"], "JP_etf": RET["1623.T"]}, "Japan only: cable makers + 1623.T")
m = (EWb.reindex(idxW).fillna(0) != 0) & (EWe.reindex(idxW).fillna(0) != 0)
say(f"  correlation of weekly results, base vs closest-ETF portfolio: {np.corrcoef(EWb.reindex(idxW)[m], EWe.reindex(idxW)[m])[0,1]:.2f}")
# incremental test: rotate only the ETF legs' signal
inc = []
for xp in XP[:200]:
    Pb_, _ = port(BASE); Pe_, _ = port({k + "_etf": RET[v] for k, v in CLOSE.items()}, xp)
    J = pd.concat([Pb_, Pe_], axis=1).fillna(0); inc.append(sr(J.mean(axis=1).values))
say(f"  incremental test, base + ETFs with the ETF legs on rotated signals: median {np.median(inc):.2f}, share >= real {np.mean(np.array(inc) >= sr(EWc)):.3f}")

# ------------------------------------------------------------ 5. walk-forward choice of ETF pairs
say("\n== 5. Walk-forward: each January from 2017, the 3 ETF pairs with the best past Sharpe (all weeks) are held for the year")
ETFS = F["F1 local sector ETF"] + F["F2 US thematic ETF"] + F["F3 country ETF"]
def wf(pnl, w_of):
    out = pd.Series(0.0, index=idxW); picks = {}
    for y in range(2017, 2027):
        past = {t: sr(pnl[t].loc[:f"{y-1}-12-31"].values[span(w_of[t].loc[:f"{y-1}-12-31"].values, RET[t].loc[:f"{y-1}-12-31"])]) for t in ETFS}
        past = {t: v for t, v in past.items() if not np.isnan(v) and RET[t].loc[:f"{y-1}-12-31"].notna().sum() >= 156}
        top = sorted(past, key=past.get, reverse=True)[:3]; picks[y] = top
        sel = (idxW.year == y)
        out[sel] = np.mean([pnl[t].values[sel] for t in top], axis=0)
    return out.loc["2017-01-01":], picks
Wt = {t: pd.Series(run(X, RET[t])[1], index=idxW) for t in ETFS}
WF, picks = wf(PNL, Wt)
say("  picks: " + "; ".join(f"{y} {','.join(v)}" for y, v in picks.items()))
wfp = []
for xp in XP[:100]:
    pn, ww = {}, {}
    for t in ETFS: p, w = run(xp, RET[t]); pn[t] = pd.Series(p, index=idxW); ww[t] = pd.Series(w, index=idxW)
    wfp.append(sr(wf(pn, ww)[0].values))
say(f"  walk-forward ETF-only 2017-2026: Sharpe {sr(WF.values):.2f}; placebo median {np.median(wfp):.2f}, share >= real {np.mean(np.array(wfp) >= sr(WF.values)):.3f}")
J = pd.concat([EW0.loc["2017-01-01":], WF], axis=1).fillna(0)
say(f"  base 2017-2026 {sr(EW0.loc['2017-01-01':].values):.2f}; half base + half walk-forward ETFs {sr(J.mean(axis=1).values):.2f}; correlation {J.corr().iloc[0,1]:.2f}")
say(f"\n[trials] 51 single pairs + 5 combinations + 1 walk-forward procedure = 57 tests in this search")
open(OUT + "etf_search_summary.txt", "w").write("\n".join(lines) + "\n")
pd.DataFrame({"base": EWb, "closest_etfs": EWe, "base_plus_etfs": EWc}).to_csv(OUT + "etf_combo_weekly_pnl.csv")
