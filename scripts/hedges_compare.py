"""Hedge comparison for the three-country cable-maker strategy (7 Dec 2026, exploratory).
The signal and the rule are the frozen ones (running share of Chuquicamata, Caletones and Ilo; chg8, smooth 4, sign,
hold 8, 10 % vol target per leg, 4 bp); only the instrument used to hedge each basket changes. Families tested:
  A  1:1 hedge with broad indices / index ETFs / futures / regional and MSCI funds (USD funds converted to local currency)
  B  1:1 hedge with sector indices (TOPIX-17 for Japan, KODEX sectors for Korea, Nifty sectors for India)
  C  beta-neutral hedges: rolling betas (52/104/156/260 weeks, expanding), shrunk betas, fixed full-sample betas
     (look-ahead, shown only as a bound), per-stock vs basket betas
  D  multi-factor neutral: index + sector, index + copper, index + FX, index + sector + copper, French 5 factors + momentum
  E  no hedge, copper-only hedge
  F  "hedge multiverse": every combination of defensible per-leg hedges, distribution of the portfolio Sharpe
  G  ex-ante hedge choice: each week, the hedge with the lowest trailing 104-week tracking variance
  H  why the Nikkei comes out ahead (decomposition, betas, years, stocks)
Betas and regressions use only weeks that ended two weeks before the trade (no look-ahead), except where stated.
Inputs: the project price files used by ideas_common.py, data/trading/hedges_2026-12-07/yahoo_hedges_weekly_adjclose.csv
(weekly Yahoo adjusted closes fetched by fetch_hedge_prices.py) when present, French factor zips in
data/trading/ideas_2026-12-04/. The frozen rule, the report and the quant note are not changed.
Output: <shared data>/trading/hedges_2026-12-07/hedges_summary.txt and hedges_results.csv."""
import os, io, re, zipfile, itertools, numpy as np, pandas as pd, ideas_common as c
OUT = c.ps.D + "trading/hedges_2026-12-07/"; os.makedirs(OUT, exist_ok=True)
c.OUT = OUT
say = c.Log("hedges_summary.txt"); ROWS = []
REPO = os.path.join(c.HERE, "..", "data", "trading")
idxW, W, START, END = c.idxW, c.WIN, c.START, c.END
# ------------------------------------------------------------------ prices
X = pd.DataFrame(index=c.cs.LR.index)
f_yh = os.path.join(REPO, "hedges_2026-12-07", "yahoo_hedges_weekly_adjclose.csv")
if os.path.exists(f_yh):
    A = pd.read_csv(f_yh, parse_dates=["bar_date"]).set_index("bar_date").sort_index()
    # Yahoo stamps US bars on Sunday 23:00 when its current UTC offset is applied to summer timestamps: those are Monday bars
    A.index = A.index + pd.to_timedelta((A.index.weekday == 6).astype(int), unit="D")
    A.index = A.index - pd.to_timedelta(A.index.weekday, unit="D"); A = A.groupby(level=0).last()
    X = np.log(A.astype(float)).diff()
    if "^N225" in X:
        best = max(range(-2, 3), key=lambda k: pd.concat([X["^N225"].shift(k), c.cs.LR["^N225"]], axis=1).dropna().corr().iloc[0, 1])
        say(f"[label check] new Yahoo file vs project Nikkei: best shift {best} weeks"); X = X.shift(best) if best else X
    say(f"[data] new Yahoo file: {X.shape[1]} tickers")
else:
    say("[data] new Yahoo file not found: only the project's existing price files are used")
def fwd(tk):
    """Simple return of the week after Monday m (Friday to Friday), from any available weekly file."""
    if tk in X and X[tk].notna().sum() > 100: return (np.exp(X[tk]) - 1).shift(-1).reindex(idxW)
    try: return c.fwd_any(tk)
    except KeyError: return None
BENCH = {".T": "^N225", ".KS": "^KS11", ".KQ": "^KS11", ".NS": "^NSEI"}
CLEANED = []
def clean(tk, s, broad=True):
    """Hedge data guard: a weekly return that differs from the home benchmark by more than 12 % (broad) or 18 % (sector)
    is treated as a data error (splits/unit changes in Yahoo adjusted closes) and dropped."""
    ref = {"229200.KS": "^KQ11"}.get(tk) or (next((BENCH[k] for k in BENCH if tk.endswith(k)), None) if not tk.startswith("^") else None)
    if ref is None or s is None: return s
    d = (s - fwd(ref)).abs(); bad = d > (0.12 if broad else 0.18)
    for i in s.index[bad.fillna(False).values]: CLEANED.append(f"{tk} {i:%Y-%m-%d} r={s[i]:+.3f} vs {ref} {fwd(ref)[i]:+.3f}")
    s = s.where(~bad.fillna(False))
    # weeks with no hedge price (holes in the Yahoo series) are filled with the home benchmark, so that no position is lost
    gap = s.isna() & fwd(ref).notna(); gap.loc[:s.first_valid_index()] = False
    if gap.loc[START:END].sum(): FILLED.append(f"{tk} {int(gap.loc[START:END].sum())} weeks")
    return s.where(~gap, fwd(ref))
FILLED = []
def have(tk):
    s = fwd(tk); return s is not None and s.loc[START:END].notna().mean() > 0.6
FX = {"JP": "JPY=X", "KR": "KRW=X", "IN": "INR=X"}
def local(r_usd, lg):
    fx = fwd(FX[lg])
    if fx is None or r_usd is None: return None
    fx = fx.where(fx.abs() < 0.15)  # drop spikes in Yahoo FX series
    return (1 + r_usd) * (1 + fx) - 1
# copper: LME 3-month in USD (2018+) completed with Yahoo HG=F when available, then the project's COMEX series
def copper():
    s = fwd("HG=F")
    if s is None or s.notna().sum() < 300:
        try: s = (np.exp(c.ps.R["COMEX"]) - 1).shift(-1).reindex(idxW)  # noqa
        except Exception:
            d = pd.read_csv(c.ps.D + "trading/comex_hg_weekly.csv", parse_dates=["week_monday"]).set_index("week_monday").hg_usd_lb
            s = d.pct_change().shift(-1).reindex(idxW)
    return s
CU = copper()
# ------------------------------------------------------------------ legs
STK = {lg: {t: c.cs.fwd(t).loc["2013-01-01":].reindex(idxW) for t in tks} for lg, tks in c.LEGS.items()}
def basket(cols, lg):
    L = pd.concat(cols, axis=1).clip(-.5, .5); return L.mean(axis=1).where(L.notna().sum(axis=1) >= min(2, len(c.LEGS[lg])))
def ratio1(lg, h):  return basket([y - h for y in STK[lg].values()], lg)
def unhedged(lg):   return basket(list(STK[lg].values()), lg)
def roll_beta(y, x, win=104, lag=2, shrink=0.0, expanding=False):
    if expanding: b = y.expanding(52).cov(x) / x.expanding(52).var()
    else: b = y.rolling(win, min_periods=max(26, win // 2)).cov(x) / x.rolling(win, min_periods=max(26, win // 2)).var()
    b = b.shift(lag); return (1 - shrink) * b + shrink * 1.0
def beta_leg(lg, h, per_stock=True, **kw):
    if per_stock: return basket([y - roll_beta(y, h, **kw) * h for y in STK[lg].values()], lg)
    u = unhedged(lg); return u - roll_beta(u, h, **kw) * h
def fixed_beta_leg(lg, h):
    cols = []
    for y in STK[lg].values():
        m = y.notna() & h.notna(); m &= (y.index >= START) & (y.index <= END)
        b = np.cov(y[m], h[m])[0, 1] / h[m].var(); cols.append(y - b * h)
    return basket(cols, lg)
def resid(y, Xf, win=104, lag=2):
    """y - Xf b with b from a rolling OLS (with intercept) on weeks ending `lag` weeks earlier."""
    out = pd.Series(np.nan, index=y.index); Xv = Xf.values; yv = y.values
    for i in range(win + lag, len(y)):
        lo, hi = i - win - lag, i - lag; Y, Z = yv[lo:hi], Xv[lo:hi]; m = ~np.isnan(Y) & ~np.isnan(Z).any(axis=1)
        if m.sum() < 52 or np.isnan(yv[i]) or np.isnan(Xv[i]).any(): continue
        b = np.linalg.lstsq(np.column_stack([np.ones(m.sum()), Z[m]]), Y[m], rcond=None)[0]; out.iloc[i] = yv[i] - Xv[i] @ b[1:]
    return out
def multi_leg(lg, facs, win=104):
    Xf = pd.concat(facs, axis=1).reindex(idxW); return basket([resid(y, Xf, win) for y in STK[lg].values()], lg)
# ------------------------------------------------------------------ evaluation
P0 = c.P0
def evaluate(lg, r, family, name, n_plac=0):
    if r is None or r.loc[START:END].notna().sum() < 150: return None
    p, w = c.run(c.x0, lg, r=r); first = max(r.first_valid_index(), START)
    s = c.sr(p.loc[first:END]); s0 = c.sr(P0[lg].loc[first:END])
    pl = np.nan
    if n_plac:
        g = np.random.default_rng(29); sims = []
        for _ in range(n_plac):
            xs = pd.Series(np.roll(c.x0.values, int(g.integers(52, 520))), index=c.x0.index); sims.append(c.sr(c.run(xs, lg, r=r)[0].loc[first:END]))
        pl = (np.sum(np.array(sims) >= s) + 1) / (n_plac + 1)
    row = dict(leg=lg, family=family, hedge=name, sharpe=s, frozen_same_weeks=s0, ann_ret=p.loc[first:END].mean() * 52 * 100,
               resid_vol=r.loc[first:END].std() * np.sqrt(52) * 100, avg_abs_w=w.loc[first:END].abs().mean(), from_=f"{first:%Y-%m}", placebo_p=pl)
    ROWS.append(row); return row, p
def show(row):
    if row is None: return
    row = row[0]; pl = f"  placebo p {row['placebo_p']:.3f}" if row['placebo_p'] == row['placebo_p'] else ""
    say(f"  {row['leg']} {row['hedge']:44s} SR {row['sharpe']:5.2f}  (frozen same weeks {row['frozen_same_weeks']:4.2f}; {row['ann_ret']:4.1f} %/yr; "
        f"hedged-basket vol {row['resid_vol']:4.1f} %; |w| {row['avg_abs_w']:.2f}; from {row['from_']}){pl}")
say(f"Base (frozen rule, home index 1:1): {c.fmt(c.stats(P0))}; window {START:%Y-%m-%d} .. {END:%Y-%m-%d}")
SER = {}  # leg -> name -> hedged basket return (for the multiverse)
def add(lg, family, name, r, keep=False, n_plac=0):
    res = evaluate(lg, r, family, name, n_plac); show(res)
    if keep and res is not None: SER.setdefault(lg, {})[name] = r
    return res
# ------------------------------------------------------------------ A broad / regional
BROAD = {"JP": [("Nikkei 225 (frozen)", "^N225", None), ("Nikkei ETF 1321.T", "1321.T", None), ("TOPIX ETF 1306.T", "1306.T", None),
                ("TOPIX ETF 1348.T", "1348.T", None), ("TOPIX Core30 ETF 1311.T", "1311.T", None), ("JPX-Nikkei 400 ETF 1591.T", "1591.T", None),
                ("JPX-Nikkei 400 ETF 1593.T", "1593.T", None), ("TOPIX small (1312.T)", "1312.T", None), ("Nikkei futures NIY=F", "NIY=F", None),
                ("MSCI Japan EWJ (in JPY)", "EWJ", "usd"), ("MSCI Japan small SCJ (in JPY)", "SCJ", "usd"), ("MSCI Japan hedged DXJ", "DXJ", None),
                ("MSCI AC Asia ex JP AAXJ (in JPY)", "AAXJ", "usd"), ("MSCI Pacific VPL (in JPY)", "VPL", "usd"), ("MSCI ACWI (in JPY)", "ACWI", "usd")],
         "KR": [("KOSPI (frozen)", "^KS11", None), ("KOSPI 200", "^KS200", None), ("KODEX 200 069500.KS", "069500.KS", None), ("KOSDAQ", "^KQ11", None),
                ("KODEX KOSDAQ150 229200.KS", "229200.KS", None), ("MSCI Korea EWY (in KRW)", "EWY", "usd"), ("MSCI AC Asia ex JP AAXJ (in KRW)", "AAXJ", "usd"),
                ("MSCI EM EEM (in KRW)", "EEM", "usd"), ("MSCI ACWI (in KRW)", "ACWI", "usd")],
         "IN": [("Nifty 50 (frozen)", "^NSEI", None), ("Nifty BeES", "NIFTYBEES.NS", None), ("Nifty 100", "^CNX100", None), ("Nifty 500", "^CRSLDX", None),
                ("Nifty Midcap 50", "^NSEMDCP50", None), ("Nifty Midcap 100", "NIFTY_MIDCAP_100.NS", None), ("Nifty Midcap 150 BeES", "MID150BEES.NS", None),
                ("Nifty Next 50 (JUNIORBEES)", "JUNIORBEES.NS", None), ("Nifty Smallcap", "^CNXSC", None), ("MSCI India INDA (in INR)", "INDA", "usd"),
                ("MSCI India small SMIN (in INR)", "SMIN", "usd"), ("MSCI EM EEM (in INR)", "EEM", "usd"), ("MSCI ACWI (in INR)", "ACWI", "usd")]}
def hser(lg, tk, cur):
    s = clean(tk, fwd(tk))
    if s is None: return None
    return local(s, lg) if cur == "usd" else s
H = {lg: {} for lg in BROAD}
say("\n== A. 1:1 hedge with broad, regional and MSCI indices")
for lg, lst in BROAD.items():
    for name, tk, cur in lst:
        h = hser(lg, tk, cur)
        if h is None or h.loc[START:END].notna().mean() < 0.6: say(f"  {lg} {name:44s} (no data)"); continue
        H[lg][name] = h; add(lg, "A broad 1:1", name, ratio1(lg, h), keep=True)
SECT = {"JP": {"1617.T": "Foods", "1618.T": "Energy res.", "1619.T": "Construction", "1620.T": "Raw materials & chem.", "1621.T": "Pharma",
               "1622.T": "Autos", "1623.T": "Steel & nonferrous", "1624.T": "Machinery", "1625.T": "Electric appliances", "1626.T": "IT & services",
               "1627.T": "Electric power & gas", "1628.T": "Transport", "1629.T": "Trading cos.", "1630.T": "Retail", "1631.T": "Banks",
               "1632.T": "Financials ex banks", "1633.T": "Real estate"},
        "KR": {"139240.KS": "KODEX steels & materials", "139230.KS": "KODEX heavy industry", "117700.KS": "KODEX construction", "091160.KS": "KODEX semis",
               "091180.KS": "KODEX autos", "102960.KS": "KODEX machinery", "117460.KS": "KODEX energy & chem.", "117680.KS": "KODEX steel", "139220.KS": "KODEX construction 2",
               "305720.KS": "KODEX batteries"},
        "IN": {"^CNXINFRA": "Nifty Infra", "INFRABEES.NS": "Infra BeES", "^CNXMETAL": "Nifty Metal", "^CNXAUTO": "Nifty Auto", "^CNXENERGY": "Nifty Energy",
               "^CNXIT": "Nifty IT", "CPSEETF.NS": "CPSE ETF", "AUTOBEES.NS": "Auto BeES"}}
say("\n== B. 1:1 hedge with sector indices")
for lg, d in SECT.items():
    for tk, name in d.items():
        h = clean(tk, fwd(tk), broad=False)
        if h is None or h.loc[START:END].notna().mean() < 0.6: say(f"  {lg} {name + ' ' + tk:44s} (no data)"); continue
        H[lg][f"{name} {tk}"] = h; add(lg, "B sector 1:1", f"{name} {tk}", ratio1(lg, h), keep=lg != "JP" or tk in ("1623.T", "1625.T", "1624.T"))
COMPO = {"JP": ["Nikkei 225 (frozen)", "TOPIX ETF 1306.T", "TOPIX Core30 ETF 1311.T", "JPX-Nikkei 400 ETF 1591.T", "MSCI Japan EWJ (in JPY)"],
         "KR": ["KOSPI (frozen)", "KODEX 200 069500.KS", "KOSDAQ", "MSCI Korea EWY (in KRW)"],
         "IN": ["Nifty 50 (frozen)", "Nifty 100", "Nifty 500", "Nifty Midcap 50", "MSCI India INDA (in INR)"]}
say("\n== A2. composite hedge: equal-weighted average of the local broad indices (no choice among them)")
for lg, names in COMPO.items():
    hs = [H[lg][n] for n in names if n in H[lg]]; h = pd.concat(hs, axis=1).mean(axis=1, skipna=False)
    add(lg, "A2 composite", "average of local broad indices 1:1", ratio1(lg, h), keep=True)
    add(lg, "A2 composite", "  average of local broad indices, beta 104w", beta_leg(lg, h, win=104))
say("  data guard dropped these hedge weeks: " + "; ".join(CLEANED))
say("  missing hedge weeks filled with the home benchmark: " + "; ".join(FILLED))
# ------------------------------------------------------------------ C beta-neutral
say("\n== C. beta-neutral hedges (per-stock betas unless stated; betas from weeks ending 2 weeks before)")
MAINB = {"JP": ["Nikkei 225 (frozen)", "TOPIX ETF 1306.T", "JPX-Nikkei 400 ETF 1591.T", "MSCI Japan EWJ (in JPY)", "Steel & nonferrous 1623.T", "Electric appliances 1625.T"],
         "KR": ["KOSPI (frozen)", "KOSPI 200", "KODEX 200 069500.KS", "KOSDAQ", "MSCI Korea EWY (in KRW)"],
         "IN": ["Nifty 50 (frozen)", "Nifty 500", "Nifty Midcap 100", "Nifty Midcap 150 BeES", "Nifty BeES", "MSCI India INDA (in INR)"]}
for lg, names in MAINB.items():
    for nm in names:
        if nm not in H[lg]: continue
        h = H[lg][nm]
        add(lg, "C beta", f"beta 104w vs {nm}", beta_leg(lg, h, win=104), keep=True)
        for win in (52, 156, 260): add(lg, "C beta", f"  beta {win}w vs {nm}", beta_leg(lg, h, win=win))
        add(lg, "C beta", f"  beta expanding vs {nm}", beta_leg(lg, h, expanding=True))
        add(lg, "C beta", f"  beta 104w shrunk 1/3 to 1 vs {nm}", beta_leg(lg, h, win=104, shrink=1 / 3))
        add(lg, "C beta", f"  basket beta 104w vs {nm}", beta_leg(lg, h, per_stock=False, win=104))
        add(lg, "C beta (look-ahead)", f"  FIXED full-sample beta vs {nm}", fixed_beta_leg(lg, h))
# ------------------------------------------------------------------ D multi-factor
say("\n== D. multi-factor neutral (rolling 104-week regression of each stock, residual traded)")
def first_ok(lg, names):
    for n in names:
        if n in H[lg]: return n, H[lg][n]
    return None, None
IDX = {lg: first_ok(lg, [MAINB[lg][0]]) for lg in MAINB}
CAPW = {"JP": first_ok("JP", ["TOPIX ETF 1306.T"]), "KR": first_ok("KR", ["KOSPI 200", "KODEX 200 069500.KS"]), "IN": first_ok("IN", ["Nifty 500", "Nifty BeES"])}
SEC = {"JP": first_ok("JP", ["Steel & nonferrous 1623.T"]), "KR": first_ok("KR", ["KODEX steels & materials 139240.KS"]), "IN": first_ok("IN", ["Nifty Infra ^CNXINFRA", "Infra BeES INFRABEES.NS"])}
for lg in MAINB:
    i_n, i_s = IDX[lg]; c_n, c_s = CAPW[lg]; s_n, s_s = SEC[lg]; fx = fwd(FX[lg]); cu = local(CU, lg)
    add(lg, "D multi", f"{i_n.split(' (')[0]} + {s_n.split(' ')[0]} sector", multi_leg(lg, [i_s, s_s]), keep=True)
    add(lg, "D multi", f"{c_n} + {s_n.split(' ')[0]} sector", multi_leg(lg, [c_s, s_s]), keep=True)
    if cu is not None: add(lg, "D multi", f"{i_n.split(' (')[0]} + copper", multi_leg(lg, [i_s, cu]), keep=True)
    if fx is not None: add(lg, "D multi", f"{i_n.split(' (')[0]} + FX (USD)", multi_leg(lg, [i_s, fx]))
    if cu is not None: add(lg, "D multi", f"{i_n.split(' (')[0]} + sector + copper", multi_leg(lg, [i_s, s_s, cu]), keep=True)
    if lg == "JP":
        add(lg, "D multi", "Nikkei + TOPIX (both, rolling)", multi_leg(lg, [H["JP"]["Nikkei 225 (frozen)"], H["JP"]["TOPIX ETF 1306.T"]]), keep=True)
        sec_all = [H["JP"][k] for k in H["JP"] if re.search(r"16(1[7-9]|2\d|3[0-3])\.T$", k)]
        if len(sec_all) >= 10:
            # first principal components of the 17 sectors as statistical factors (estimated on past weeks only, refreshed yearly)
            S = pd.concat(sec_all, axis=1).reindex(idxW); pcs = pd.DataFrame(index=idxW, columns=range(3), dtype=float)
            for yr in range(2014, 2027):
                past = S.loc[f"{yr-4}-01-01":f"{yr-1}-12-15"].dropna()
                if len(past) < 100: continue
                v = np.linalg.svd(past - past.mean(), full_matrices=False)[2][:3]
                cur = S.loc[f"{yr}-01-01":f"{yr}-12-31"]; pcs.loc[cur.index] = (cur.values @ v.T)
            add(lg, "D multi", "3 statistical factors (PCA of 17 sectors)", multi_leg(lg, [pcs[0], pcs[1], pcs[2]]))
# French factors
RAW = os.path.join(REPO, "ideas_2026-12-04")
def read_zip(name, daily=True):
    z = zipfile.ZipFile(os.path.join(RAW, name)); txt = z.read(z.namelist()[0]).decode("latin-1").splitlines()
    i = next(k for k, l in enumerate(txt) if ("Mkt-RF" in l or "WML" in l or "Mom" in l) and "," in l)
    cols = ["date"] + [x.strip() for x in txt[i].split(",")[1:]]; rows = []
    for l in txt[i + 1:]:
        p = [x.strip() for x in l.split(",")]
        if len(p) != len(cols) or not re.fullmatch(r"\d{8}" if daily else r"\d{6}", p[0]):
            if rows: break
            continue
        rows.append(p)
    d = pd.DataFrame(rows, columns=cols); d["date"] = pd.to_datetime(d.date, format="%Y%m%d" if daily else "%Y%m")
    return d.set_index("date").astype(float) / 100
def weekly(d):
    lab = d.index + pd.to_timedelta((4 - d.index.weekday) % 7, unit="D"); w = d.groupby(lab).sum(); w.index = w.index - pd.Timedelta(days=11)
    return w.reindex(idxW)
FF = {}
for lg, (f5, fm) in {"JP": ("Japan_5_Factors_Daily_CSV.zip", "Japan_Mom_Factor_Daily_CSV.zip"), "KR": ("Asia_Pacific_ex_Japan_5_Factors_Daily_CSV.zip", "Asia_Pacific_ex_Japan_Mom_Factor_Daily_CSV.zip")}.items():
    if os.path.exists(os.path.join(RAW, f5)):
        F = read_zip(f5).join(read_zip(fm), how="left"); F = F.drop(columns=[k for k in F if k.upper() == "RF"]); FF[lg] = weekly(F)
for lg, F in FF.items():
    add(lg, "D French", "French 5 factors + momentum (USD), rolling 104w", multi_leg(lg, [F[k] for k in F]), keep=True)
    add(lg, "D French", "French market only (USD), rolling 104w", multi_leg(lg, [F[F.columns[0]]]))
    add(lg, "D French", f"{IDX[lg][0].split(' (')[0]} + French SMB HML RMW CMA WML", multi_leg(lg, [IDX[lg][1]] + [F[k] for k in F.columns[1:]]))
# ------------------------------------------------------------------ E no hedge / copper only
say("\n== E. no hedge, copper-only hedges")
for lg in MAINB:
    add(lg, "E none", "no hedge (long/short the raw basket)", unhedged(lg), keep=True)
    cu = local(CU, lg)
    if cu is not None:
        add(lg, "E copper", "copper only, beta 104w (in local ccy)", beta_leg(lg, cu, win=104))
        add(lg, "E copper", f"{IDX[lg][0].split(' (')[0]} 1:1, then copper beta 104w",
            basket([(y - IDX[lg][1]) - roll_beta(y - IDX[lg][1], cu) * cu for y in STK[lg].values()], lg), keep=True)
# ------------------------------------------------------------------ placebo p for the main contenders
say("\n== Placebo p (300 time shifts of the signal) for the main hedges of each leg")
MAINP = {"JP": ["Nikkei 225 (frozen)", "TOPIX ETF 1306.T", "beta 104w vs TOPIX ETF 1306.T", "beta 104w vs Nikkei 225 (frozen)", "MSCI Japan EWJ (in JPY)",
                "Steel & nonferrous 1623.T", "Electric appliances 1625.T", "French 5 factors + momentum (USD), rolling 104w", "no hedge (long/short the raw basket)"],
         "KR": ["KOSPI (frozen)", "KOSPI 200", "KOSDAQ", "beta 104w vs KOSPI (frozen)"], "IN": ["Nifty 50 (frozen)", "Nifty 500", "Nifty Midcap 100", "beta 104w vs Nifty 50 (frozen)", "beta 104w vs Nifty 500"]}
for lg, names in MAINP.items():
    for nm in names:
        if nm in SER.get(lg, {}): add(lg, "placebo", nm, SER[lg][nm], n_plac=300)
# ------------------------------------------------------------------ F multiverse
say("\n== F. hedge multiverse: portfolio Sharpe over every combination of kept per-leg hedges")
PL = {lg: {nm: c.run(c.x0, lg, r=r)[0] for nm, r in SER[lg].items()} for lg in SER}
combos = list(itertools.product(*[list(PL[lg].items()) for lg in ("JP", "KR", "IN")]))
first = max(max(r.first_valid_index() for r in SER[lg].values()) for lg in SER)
vals = np.array([c.sr(pd.concat([a[1], b[1], d[1]], axis=1).mean(axis=1).loc[START:END]) for a, b, d in combos])
say(f"  {len(combos)} combinations ({', '.join(f'{lg} {len(PL[lg])}' for lg in PL)}); EW Sharpe median {np.median(vals):.2f}, "
    f"10th pct {np.percentile(vals, 10):.2f}, 90th pct {np.percentile(vals, 90):.2f}, min {vals.min():.2f}, max {vals.max():.2f}; "
    f"share > 0.5: {np.mean(vals > .5)*100:.0f} %, > 1.0: {np.mean(vals > 1)*100:.0f} %; frozen {c.sr(P0.EW.loc[START:END]):.2f} ranks {np.mean(vals < c.sr(P0.EW.loc[START:END]))*100:.0f}th pct")
for lg in PL:
    s = pd.Series({nm: c.sr(p.loc[START:END]) for nm, p in PL[lg].items()})
    say(f"  {lg} leg over its {len(s)} kept hedges: median {s.median():.2f}, min {s.min():.2f} ({s.idxmin()}), max {s.max():.2f} ({s.idxmax()})")
pd.DataFrame([(a[0], b[0], d[0], v) for (a, b, d), v in zip(combos, vals)], columns=["JP", "KR", "IN", "EW_sharpe"]).to_csv(OUT + "multiverse.csv", index=False)
# defensible pre-set portfolios
say("\n  Pre-set portfolios (one rule for all three legs):")
def preset(name, picks):
    if not all(p in PL[lg] for lg, p in picks.items()): say(f"    {name:52s} (missing series)"); return
    e = pd.concat([PL[lg][p] for lg, p in picks.items()], axis=1).mean(axis=1); say(f"    {name:52s} EW SR {c.sr(e.loc[START:END]):.2f}")
preset("home benchmark 1:1 (frozen)", {"JP": "Nikkei 225 (frozen)", "KR": "KOSPI (frozen)", "IN": "Nifty 50 (frozen)"})
preset("broadest cap-weighted index 1:1", {"JP": "TOPIX ETF 1306.T", "KR": "KODEX 200 069500.KS", "IN": "Nifty 500"})
preset("broadest cap-weighted index, beta 104w", {"JP": "beta 104w vs TOPIX ETF 1306.T", "KR": "beta 104w vs KODEX 200 069500.KS", "IN": "beta 104w vs Nifty 500"})
preset("average of the local broad hedges 1:1", {lg: "average of local broad indices 1:1" for lg in PL})
preset("home benchmark, beta 104w", {"JP": "beta 104w vs Nikkei 225 (frozen)", "KR": "beta 104w vs KOSPI (frozen)", "IN": "beta 104w vs Nifty 50 (frozen)"})
preset("MSCI country fund 1:1 (local ccy)", {"JP": "MSCI Japan EWJ (in JPY)", "KR": "MSCI Korea EWY (in KRW)", "IN": "MSCI India INDA (in INR)"})
preset("MSCI country fund, beta 104w", {"JP": "beta 104w vs MSCI Japan EWJ (in JPY)", "KR": "beta 104w vs MSCI Korea EWY (in KRW)", "IN": "beta 104w vs MSCI India INDA (in INR)"})
preset("regional MSCI AC Asia ex JP 1:1", {"JP": "MSCI AC Asia ex JP AAXJ (in JPY)", "KR": "MSCI AC Asia ex JP AAXJ (in KRW)", "IN": "MSCI EM EEM (in INR)"})
preset("MSCI ACWI 1:1", {"JP": "MSCI ACWI (in JPY)", "KR": "MSCI ACWI (in KRW)", "IN": "MSCI ACWI (in INR)"})
preset("index + sector neutral", {lg: next((k for k in PL[lg] if k.startswith(IDX[lg][0].split(' (')[0]) and 'sector' in k and 'copper' not in k), "") for lg in PL})
preset("index + sector + copper neutral", {lg: next((k for k in PL[lg] if 'sector + copper' in k), "") for lg in PL})
preset("no hedge", {lg: "no hedge (long/short the raw basket)" for lg in PL})
# ------------------------------------------------------------------ G ex-ante choice
say("\n== G. ex-ante hedge choice: each week, the broad hedge with the lowest tracking variance over the past 104 weeks (lag 2)")
for lg in ("JP", "KR", "IN"):
    cands = {k: v for k, v in SER[lg].items() if not k.startswith("no hedge")}
    TR = pd.DataFrame({k: v for k, v in cands.items()}).reindex(idxW)
    var = TR.pow(2).rolling(104, min_periods=52).mean().shift(2)
    pick = var.fillna(np.inf).idxmin(axis=1).where(var.notna().any(axis=1)); r = pd.Series([TR.at[i, k] if isinstance(k, str) else np.nan for i, k in pick.items()], index=idxW)
    res = add(lg, "G ex-ante", f"min tracking variance among {len(cands)} hedges", r)
    say(f"     most picked: {pick.loc[START:END].value_counts().head(3).to_dict()}")
    TR1 = pd.DataFrame({k: H[lg][k] for k in [b[0] for b in BROAD[lg]] if k in H[lg]})
    v1 = pd.DataFrame({k: ratio1(lg, TR1[k]).pow(2).rolling(104, min_periods=52).mean().shift(2) for k in TR1}); p1 = v1.fillna(np.inf).idxmin(axis=1).where(v1.notna().any(axis=1))
    R1 = pd.DataFrame({k: ratio1(lg, TR1[k]) for k in TR1}); r1 = pd.Series([R1.at[i, k] if isinstance(k, str) else np.nan for i, k in p1.items()], index=idxW)
    add(lg, "G ex-ante", f"min tracking variance among {len(TR1)} broad 1:1 hedges", r1)
    say(f"     most picked: {p1.loc[START:END].value_counts().head(3).to_dict()}")
# ------------------------------------------------------------------ H why the Nikkei
say("\n== H. why the Nikkei hedge comes out ahead for Japan")
N, T = H["JP"]["Nikkei 225 (frozen)"], H["JP"].get("TOPIX ETF 1306.T")
pN, wN = c.run(c.x0, "JP", r=ratio1("JP", N)); pT, wT = c.run(c.x0, "JP", r=ratio1("JP", T))
b = unhedged("JP"); win = (idxW >= START) & (idxW <= END)
def ann(x): return np.nanmean(x[win]) * 52 * 100
say(f"  Weights of the Nikkei version applied to the pieces: basket-TOPIX {ann(wN * (b - T)):+.2f} %/yr, TOPIX-Nikkei {ann(wN * (T - N)):+.2f} %/yr, total {ann(pN):+.2f} %/yr (costs incl.)")
say(f"  TOPIX version: {ann(pT):+.2f} %/yr, avg |w| {np.abs(wT[win]).mean():.2f} vs {np.abs(wN[win]).mean():.2f} (Nikkei version)")
sNT = c.run(c.x0, "JP", r=T - N)[0]; say(f"  Frozen rule applied to TOPIX-Nikkei on its own: SR {c.sr(sNT.loc[START:END]):.2f}")
for nm, h in [("Nikkei", N), ("TOPIX", T)]:
    m = win & b.notna().values & h.notna().values
    bb = np.cov(b[m], h[m])[0, 1] / h[m].var(); cc = np.corrcoef(b[m], h[m])[0, 1]
    say(f"  basket beta to {nm} {bb:.2f}, correlation {cc:.2f}, vol of basket-{nm} {np.nanstd((b - h)[m]) * np.sqrt(52) * 100:.1f} %/yr")
say("  Year by year (P&L %, Nikkei version | TOPIX version | contribution of TOPIX-Nikkei with Nikkei weights | sign of mean position):")
df = pd.DataFrame({"N": pN, "TX": pT, "tilt": wN * (T - N), "w": wN}).loc[START:END]
for y, g in df.groupby(df.index.year):
    say(f"    {y}: {g.N.sum()*100:+6.2f} | {g.TX.sum()*100:+6.2f} | {g.tilt.sum()*100:+6.2f} | {np.sign(g.w.mean()):+.0f}")
say("  Per stock (stock minus hedge, frozen rule, SR): " + "; ".join(
    f"{t} vs Nikkei {c.sr(c.run(c.x0, 'JP', r=(STK['JP'][t] - N).clip(-.5, .5))[0].loc[START:END]):.2f}, vs TOPIX {c.sr(c.run(c.x0, 'JP', r=(STK['JP'][t] - T).clip(-.5, .5))[0].loc[START:END]):.2f}" for t in STK["JP"]))
for cut in ("2022-12-31", "2023-12-31"):
    say(f"  up to {cut[:4]}: vs Nikkei {c.sr(pN.loc[START:cut]):.2f}, vs TOPIX {c.sr(pT.loc[START:cut]):.2f}")
# long and short periods separately
for sgn, lab in [(1, "long-basket"), (-1, "short-basket")]:
    m = np.sign(wN) == sgn
    say(f"  {lab} weeks ({m.loc[START:END].sum()}): mean weekly return of basket-TOPIX {np.nanmean((b - T)[m & win]) * 100:+.3f} %, of TOPIX-Nikkei {np.nanmean((T - N)[m & win]) * 100:+.3f} %")
pd.DataFrame(ROWS).to_csv(OUT + "hedges_results.csv", index=False)
say.save()
