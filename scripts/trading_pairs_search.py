"""Search for trading pairs independent of the Japanese cable-maker candidate, 2013-2026.

Question: besides "Americas smelter share -> Japanese cable makers vs Nikkei", does any other
satellite signal predict any other copper-related asset well enough to survive the same controls?

Signals (Sunday week ends, traded 8 days later as in trading_search_2013_2026.py, whose data and
signal code are reused unchanged): world running share, number stopped, the four regional shares,
stop/restart counts, plus the running share of each country with a smelter.
Transforms, positions, holding, sizing and costs: identical to the 2013-2026 search.
Instruments (weekly closes of free Yahoo series, data/trading/pairs_search/yahoo_weekly_logret.csv):
copper miners, smelters, fabricators and trading houses, each minus its home index; country baskets of
the same; copper-exporter and importer currencies. A position decided on Monday m is held from the
Friday close of that week to the next Friday close (4 days later than the Monday convention, so it never
uses a price before the decision).
Second family: each listed operator's own smelters -> that operator's shares minus its index.
Controls: share of strategies > 0, best and top 1 % against 100 time-shift placebos of the whole search,
walk-forward selection (each January the 10 best on past years only, from 2016), correlation with the
candidate, and the same numbers with the candidate family (Americas/Chile/Peru signals on Japanese
assets) removed."""
import os, sys, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "trading_search_2013_2026.py")).read()
exec(compile(src.split("# ------------------------------------------------------------------ vectorised backtest")[0], "search_prefix", "exec"))
OUTP = D + "trading/pairs_search/"; os.makedirs(OUTP, exist_ok=True); lines = []
def say(s): print(s, flush=True); lines.append(s)

# ------------------------------------------------------------------ instruments
LR = pd.read_csv(OUTP + "yahoo_weekly_logret.csv", parse_dates=["week_monday"]).set_index("week_monday")
# The weekly file labels each Yahoo bar with the Monday BEFORE the bar's week (checked on the Nikkei, March 2020):
# put every return on the Monday of its own week, so that fwd() below earns the week after the decision as documented.
LR.index = LR.index + pd.Timedelta(days=7)
def fwd(tk):
    """Simple return from the Friday close of week m to the Friday close of week m+1, indexed by Monday m."""
    return (np.exp(LR[tk]) - 1).shift(-1).reindex(idxW)
HOME = {".T": "^N225", ".KS": "^KS11", ".SS": "000001.SS", ".SZ": "399001.SZ", ".HK": "^HSI", ".NS": "^NSEI",
        ".DE": "^MDAXI", ".WA": "ETFBW20TR.WA", ".ST": "^OMX", ".L": "^FTSE", ".BR": "^BFX", ".MI": "FTSEMIB.MI",
        ".PA": "^FCHI", ".TO": "^GSPTSE", ".AX": "^AXJO", "": "^GSPC"}
def home(tk):
    for suf, ix in HOME.items():
        if suf and tk.endswith(suf): return ix
    return HOME[""]
GROUPS = {
    "JP_smelters": ["5711.T", "5713.T", "5706.T", "5714.T", "5020.T"], "JP_cable": ["5801.T", "5802.T", "5803.T", "5805.T"],
    "JP_traders": ["8058.T", "8031.T", "8001.T", "8002.T", "8053.T"], "KR_copper": ["006260.KS", "103140.KS", "010130.KS"],
    "CN_A_copper": ["600362.SS", "000630.SZ", "000878.SZ", "601899.SS", "603993.SS", "601168.SS", "002203.SZ"],
    "HK_copper": ["0358.HK", "2899.HK", "0661.HK"], "IN_copper": ["HINDALCO.NS", "VEDL.NS", "HINDCOPPER.NS"],
    "EU_copper": ["NDA.DE", "KGH.WA", "BOL.ST", "UMI.BR", "PRY.MI", "NEX.PA"], "UK_miners": ["GLEN.L", "ANTO.L", "RIO.L", "AAL.L"],
    "US_copper": ["FCX", "SCCO", "TECK", "BVN", "MLI", "COPX"], "CA_miners": ["FM.TO", "LUN.TO", "HBM.TO", "IVN.TO"],
    "AU_miners": ["BHP.AX", "SFR.AX"]}
RETN = {}
for g, tks in GROUPS.items():
    legs = []
    for tk in tks:
        r = fwd(tk) - fwd(home(tk)); RETN[tk] = r; legs.append(r)
    RETN["B_" + g] = pd.concat(legs, axis=1).mean(axis=1, skipna=True).where(pd.concat(legs, axis=1).notna().sum(axis=1) >= 2)
for fx in ["CLP=X", "PEN=X", "AUDUSD=X", "ZAR=X", "KRW=X", "CNY=X", "JPY=X"]: RETN["FX_" + fx] = fwd(fx)
RETN["FX_CLP_PEN"] = (RETN["FX_CLP=X"] + RETN["FX_PEN=X"]) / 2
for kk in RETN: RETN[kk] = RETN[kk].loc["2013-01-01":].clip(-0.5, 0.5).reindex(idxW)
FXK = {kk for kk in RETN if kk.startswith("FX_")}
FAMILY = {}
for g, tks in GROUPS.items():
    for tk in tks + ["B_" + g]: FAMILY[tk] = g
for kk in FXK: FAMILY[kk] = "FX"
say(f"[data] {len(RETN)} instruments: " + ", ".join(sorted(RETN)))

# ------------------------------------------------------------------ signals: add every country share
COUNTRIES = sorted(st.country.unique())
for cn in COUNTRIES:
    if cn in ("DR Congo",): continue
    g = k[k.country == cn].groupby("week_end")[["run", "cap"]].sum(); tot = st[st.country == cn].groupby("week_end").cap.sum()
    S[f"C_{cn.replace(' ', '')}_share"] = (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index))
SIGN = list(S)
say(f"[signals] {len(SIGN)}: " + ", ".join(SIGN))
Z0 = zmatrix(); ZN = list(Z0.columns)
CAND_SIG = {"AmericasAF_share", "C_Chile_share", "C_Peru_share"}
def is_cand_family(sig, inst): return sig in CAND_SIG and FAMILY.get(inst, "").startswith("JP")

# ------------------------------------------------------------------ engine: yearly sufficient statistics
yrs = idxW.year.values; YEARS = np.arange(2013, 2027)
VOLN = {kk: T.past_vol(v).values for kk, v in RETN.items()}
RVN = {kk: v.fillna(0).values for kk, v in RETN.items()}; VALN = {kk: v.notna().values for kk, v in RETN.items()}
COMBOS = [(pos, hold, dr) for pos in ["sign", "scaled"] for hold in [1, 8] for dr in [1, -1]]
def raw_of(Zv, pos, hold):
    raw0 = np.sign(Zv) if pos == "sign" else np.clip(Zv / 2, -1, 1); raw0 = np.where(np.isnan(Zv), np.nan, raw0)
    return pd.DataFrame(raw0).rolling(hold, min_periods=1).mean().values if hold > 1 else raw0
def pnl_block(raw, inst, dr):
    w = np.nan_to_num(np.clip(np.nan_to_num(raw) * (0.10 / VOLN[inst])[:, None], -1, 1)); w[~VALN[inst]] = 0
    cost = (2e-4 if inst in FXK else 4e-4) * np.abs(np.diff(w, axis=0, prepend=0))
    return dr * w * RVN[inst][:, None] - cost
def yearly_stats(Z, insts):
    """Per strategy and year: sum, sum of squares and number of live weeks. Returns arrays (n_strat, n_years) and keys."""
    Zv = Z.values; S1, S2, NN, keys = [], [], [], []
    for pos, hold, dr in COMBOS:
        raw = raw_of(Zv, pos, hold)
        for inst in insts:
            p = pnl_block(raw, inst, dr); live = np.cumsum(np.abs(p), axis=0) > 0; p = np.where(live, p, 0)
            s1 = np.stack([p[yrs == y].sum(0) for y in YEARS], 1); s2 = np.stack([(p[yrs == y] ** 2).sum(0) for y in YEARS], 1)
            nn = np.stack([live[yrs == y].sum(0) for y in YEARS], 1)
            S1.append(s1); S2.append(s2); NN.append(nn); keys += [(j, inst, pos, hold, dr) for j in range(len(Z.columns))]
    return np.concatenate(S1), np.concatenate(S2), np.concatenate(NN), keys
def sharpe_years(S1, S2, NN, ymask):
    s1, s2, n = S1[:, ymask].sum(1), S2[:, ymask].sum(1), NN[:, ymask].sum(1)
    m = s1 / np.maximum(n, 1); v = s2 / np.maximum(n, 1) - m ** 2
    return np.where((n > 52) & (v > 0), m / np.sqrt(np.maximum(v, 1e-18)) * np.sqrt(52), np.nan)
def pnl_one(Z, key):
    j, inst, pos, hold, dr = key
    return pnl_block(raw_of(Z.values[:, [j]], pos, hold), inst, dr)[:, 0]
def shs(x):
    x = pd.Series(x); x = x[x.ne(0).cummax()]
    return x.mean() / x.std() * np.sqrt(52) if len(x) >= 40 and x.std() > 0 else np.nan
def evaluate(Z, insts, excl_cand=False, top=10, first=2016):
    S1, S2, NN, keys = yearly_stats(Z, insts)
    keep = np.array([not (excl_cand and is_cand_family(ZN[kk[0]][0], kk[1])) for kk in keys])
    S1, S2, NN = S1[keep], S2[keep], NN[keep]; keys = [kk for kk, ok in zip(keys, keep) if ok]
    a = sharpe_years(S1, S2, NN, YEARS >= 2013); h1 = sharpe_years(S1, S2, NN, YEARS < 2020); h2 = sharpe_years(S1, S2, NN, YEARS >= 2020)
    ok = ~np.isnan(a); oos = np.zeros(len(idxW)); picks = {}
    for y in range(first, 2027):
        tr = sharpe_years(S1, S2, NN, YEARS < y); tr = np.where(np.isnan(tr), -9, tr); best = np.argsort(-tr)[:top]
        picks[y] = [keys[b] for b in best]; te = yrs == y
        oos[te] = np.mean([pnl_one(Z, keys[b])[te] for b in best], axis=0)
    wf = pd.Series(oos, index=idxW)[idxW.year >= first]
    n = ok.sum(); aa = a[ok]
    summ = dict(n=int(n), share_pos=float(np.mean(aa > 0)), both=float(np.mean((h1[ok] > 0) & (h2[ok] > 0))),
                top1=float(np.sort(aa)[-max(1, n // 100):].mean()), best=float(aa.max()), wf=float(shs(wf)))
    return summ, (a, h1, h2, keys), wf, picks

if __name__ == "__main__":
    INSTS = list(RETN)
    # candidate on this data, as a reference for correlations
    jz = ZN.index(("AmericasAF_share", "chg8", 4))
    RETN["_JP_cand"] = pd.concat([RETN[t] for t in ["5801.T", "5802.T", "5803.T"]], axis=1).mean(axis=1)
    VOLN["_JP_cand"] = T.past_vol(RETN["_JP_cand"]).values; RVN["_JP_cand"] = RETN["_JP_cand"].fillna(0).values; VALN["_JP_cand"] = RETN["_JP_cand"].notna().values
    cand = pnl_one(Z0, (jz, "_JP_cand", "sign", 8, 1))
    say(f"[candidate] same rule with Friday closes from this data: Sharpe {shs(cand):.2f} (2013-19 {shs(cand[idxW < '2020']):.2f}, 2020-26 {shs(cand[idxW >= '2020']):.2f})")

    summ, (a, h1, h2, keys), wf, picks = evaluate(Z0, INSTS)
    summ_x, (ax_, h1x, h2x, keysx), wfx, picksx = evaluate(Z0, INSTS, excl_cand=True)
    say(f"[search] all: {summ}")
    say(f"[search] without candidate family: {summ_x}")
    R = pd.DataFrame([(*ZN[kk[0]], *kk[1:]) for kk in keys], columns=["signal", "transform", "smooth", "instrument", "position", "hold", "direction"])
    R["family"] = R.instrument.map(FAMILY); R["sharpe_all"], R["sharpe_h1"], R["sharpe_h2"] = a, h1, h2
    R["cand_family"] = [is_cand_family(s, i) for s, i in zip(R.signal, R.instrument)]
    R = R.dropna(subset=["sharpe_all"]); R.to_csv(OUTP + "pairs_search_results.csv", index=False)
    say("[search] best 15 outside the candidate family:\n" + R[~R.cand_family].nlargest(15, "sharpe_all").round(2).to_string(index=False))
    say("[search] best by instrument family: " + ", ".join(f"{f} {v:.2f}" for f, v in R[~R.cand_family].groupby("family").sharpe_all.max().sort_values(ascending=False).items()))
    say("[search] best by signal: " + ", ".join(f"{f} {v:.2f}" for f, v in R[~R.cand_family].groupby("signal").sharpe_all.max().sort_values(ascending=False).items()))
    say(f"[walk-forward] all: {shs(wf):.2f}; without candidate family: {shs(wfx):.2f}; by year (without): " + ", ".join(f"{y} {shs(wfx[wfx.index.year == y]):+.2f}" for y in range(2016, 2027)))
    say("[walk-forward] picks without candidate family: " + "; ".join(f"{y}: " + ",".join(sorted({f'{ZN[q[0]][0]}->{q[1]}' for q in p})) for y, p in picksx.items()))
    # correlation of the best non-candidate strategies with the candidate
    top = R[~R.cand_family].nlargest(200, "sharpe_all")
    cors = []
    for _, r_ in top.iterrows():
        j = ZN.index((r_["signal"], r_["transform"], r_["smooth"])); p = pnl_one(Z0, (j, r_["instrument"], r_["position"], r_["hold"], r_["direction"]))
        m = (p != 0) & (cand != 0); cors.append(np.corrcoef(p[m], cand[m])[0, 1] if m.sum() > 52 else np.nan)
    top = top.assign(corr_cand=cors); top.to_csv(OUTP + "pairs_top200.csv", index=False)
    say(f"[independence] top 200 outside the family: median |corr| with candidate {np.nanmedian(np.abs(cors)):.2f}; share |corr| < 0.3 {np.nanmean(np.abs(np.array(cors)) < 0.3):.2f}")
    say("[independence] best 10 with |corr| < 0.3:\n" + top[top.corr_cand.abs() < 0.3].head(10).round(2).to_string(index=False))

    # placebo: the whole search on time-shifted signals
    rng = np.random.default_rng(31); NPL = int(os.environ.get("N_PLACEBO", 100))
    SHIFTS = [int(rng.integers(52, 400)) for _ in range(NPL)]
    def one(sh):
        Zs = zmatrix(sh); s_all, *_ = evaluate(Zs, INSTS); s_x, *_ = evaluate(Zs, INSTS, excl_cand=True)
        return dict(shift=sh, **{f"all_{k_}": v for k_, v in s_all.items()}, **{f"x_{k_}": v for k_, v in s_x.items()})
    from multiprocessing import Pool
    PLF = OUTP + "pairs_search_placebo.csv"
    if os.environ.get("REUSE_PLACEBO") and os.path.exists(PLF): PL = pd.read_csv(PLF)
    else:
        with Pool(4) as pool:
            PL = []
            for i, r_ in enumerate(pool.imap_unordered(one, SHIFTS)):
                PL.append(r_); print(f"placebo {i+1}/{NPL}", flush=True)
                if i % 10 == 9: pd.DataFrame(PL).to_csv(PLF, index=False)
        PL = pd.DataFrame(PL); PL.to_csv(PLF, index=False)
    for pre, sm_ in [("all", summ), ("x", summ_x)]:
        for kk in ["share_pos", "both", "top1", "best", "wf"]:
            v = sm_[kk]; say(f"[placebo {pre}] {kk}: real {v:+.3f}, placebo median {PL[f'{pre}_{kk}'].median():+.3f}, share of placebos >= real {np.mean(PL[f'{pre}_{kk}'] >= v):.3f}")
    open(OUTP + "pairs_search_summary.txt", "w").write("\n".join(lines) + "\n")
