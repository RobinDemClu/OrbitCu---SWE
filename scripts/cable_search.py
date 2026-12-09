"""Cases similar to the candidate (Chile/Peru smelters -> Japanese cable makers): other cable makers that depend
on the copper of particular countries, with new smelters added (5 Chilean plants, Ronnskar, Zambia, Namibia,
Australia, Philippines, Miami). Not in the report (exploratory, 2 Dec 2026).

The rule is fixed in advance, exactly the candidate's: 8-week change of a running share, smoothed over 4 weeks,
position = sign, held 8 weeks, long the cable maker against its home index when the share rises; 10 % vol target,
4 bp costs, Friday closes (as trading_pairs_search.py). Each pair is judged against 300 time-shift placebos of
its own signal (52-400 weeks), and the whole family against the placebo maximum.
Usage: python cable_search.py WORK_DIR   (new_weekly_status.csv from cable_new_sites_status.py)"""
import os, sys, importlib.util, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
W = os.environ.get("CABLE_WORK") or sys.argv[1]; sys.argv = [sys.argv[0]]
spec = importlib.util.spec_from_file_location("ps", os.path.join(HERE, "trading_pairs_search.py")); ps = importlib.util.module_from_spec(spec); spec.loader.exec_module(ps)
T, idxW = ps.T, ps.idxW
OUTC = ps.D + "trading/cable_search/"; os.makedirs(OUTC, exist_ok=True); lines = []
def say(s): print(s, flush=True); lines.append(s)
# ------------------------------------------------------------ status: old S-NPP sites + new sites
NS = pd.read_csv(os.path.join(W, "new_weekly_status.csv"), parse_dates=["week_end"])
NI = pd.read_csv(os.path.join(W, "new_sites.csv")).set_index("id")
NS["cap"] = NS.site_id.map(NI.capacity_kt); NS["country"] = NS.site_id.map(NI.country)
st = pd.concat([ps.st[["site_id", "week_end", "status", "cap", "country"]], NS[["site_id", "week_end", "status", "cap", "country"]]], ignore_index=True)
st = st[st.week_end.isin(ps.st.week_end.unique())]
k = st[st.status != "unknown"].assign(run=lambda z: (z.status == "running") * z.cap)
def share(ids=None, countries=None):
    m = st.site_id.isin(ids) if ids is not None else st.country.isin(countries)
    mk = k.site_id.isin(ids) if ids is not None else k.country.isin(countries)
    g = k[mk].groupby("week_end")[["run", "cap"]].sum(); tot = st[m].groupby("week_end").cap.sum()
    return (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index))
NEWCL = ["CL-POTRERILLOS", "CL-PAIPOTE", "CL-ALTONORTE", "CL-VENTANAS", "CL-CHAGRES"]
SIG = {"Americas (candidate)": share(ids=["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]),  # Kamoa removed from the strategy (2 Dec 2026)
       "Chile+Peru, 8 plants": share(ids=["CL-CHUQUI", "CL-CALETONES", "PE-ILO"] + NEWCL),
       "New Chilean plants only": share(ids=NEWCL),
       "China": ps.S["China_share"], "India": ps.S["C_India_share"], "South Korea": ps.S["C_SouthKorea_share"],
       "Europe + Ronnskar": share(ids=list(st[st.country.isin(["Poland", "Germany", "Bulgaria"])].site_id.unique()) + ["SE-RONNSKAR"]),
       "Zambia + Namibia": share(ids=["ZM-KANSANSHI", "ZM-CHAMBISHI", "NA-TSUMEB"]),
       "Australia": share(ids=["AU-MOUNTISA", "AU-OLYMPICDAM"]), "USA (Miami)": share(ids=["US-MIAMI"]),
       "Philippines": share(ids=["PH-PASAR"]),
       "Indonesia": ps.S["C_Indonesia_share"], "Bulgaria (Pirdop)": ps.S["C_Bulgaria_share"], "Japan": ps.S["C_Japan_share"],
       "Poland (KGHM)": ps.S["C_Poland_share"], "Germany (Hamburg)": ps.S["C_Germany_share"]}
AM_WITH_KAMOA = ps.S["AmericasAF_share"]  # the group as searched (Chile, Peru, DR Congo), kept for comparison only
for n, x in list(SIG.items()):
    if x.notna().sum() < 104: say(f"[signal] {n}: only {x.notna().sum()} weeks with a known status, not tested"); del SIG[n]; continue
    say(f"[signal] {n}: {x.notna().sum()} weeks, from {x.first_valid_index():%Y-%m}, {x.round(3).diff().abs().gt(0).sum()} changes")
# ------------------------------------------------------------ instruments: cable makers minus home index
LR2 = pd.read_csv(OUTC + "yahoo_cables_weekly_logret.csv", parse_dates=["week_monday"]).set_index("week_monday")
LR2.index = LR2.index + pd.Timedelta(days=7)  # same labelling fix as ps.LR (bar labelled one week early in the file)
# 229640.KS and POLYCAB.NS were downloaded with the correct label already, so the +7 day fix above makes them one week
# late (checked on 9 Dec 2026: they correlate with their index of the previous week, 0.35 / 0.45, not the same week);
# move them back one week.
for _tk in ["229640.KS", "POLYCAB.NS"]: LR2[_tk] = LR2[_tk].shift(-1)
LR = ps.LR.join(LR2, how="outer")
def fwd(tk): return (np.exp(LR[tk]) - 1).shift(-1).reindex(idxW)
HOME = dict(ps.HOME, **{".TW": "^TWII", ".CO": "^OMXC25", ".JO": "^J203.JO", ".JK": "^JKSE"})
def home(tk):
    for suf, ix in HOME.items():
        if suf and tk.endswith(suf): return ix
    return HOME[""]
# Hedge (decided 9 Dec 2026): Japanese stocks are hedged beta-neutral against the Nikkei 225, with each stock's rolling
# 104-week beta (at least 52 weeks, from 2013) lagged two weeks so that it is known at the trade; all other stocks are
# hedged 1:1 against their home index. CABLE_HEDGE=1to1 restores the 1:1 hedge for every stock.
HEDGE_MODE = os.environ.get("CABLE_HEDGE", "beta_jp")
def hedge(tk, f=None):
    """Return of the hedge held against stock tk (same index and units as f(tk)); f defaults to fwd."""
    f = f or fwd; ix = home(tk); hh = f(ix)
    if HEDGE_MODE != "beta_jp" or ix != "^N225": return hh
    y = f(tk).loc["2013-01-01":].reindex(idxW); hx = hh.reindex(idxW)
    b = (y.rolling(104, min_periods=52).cov(hx) / hx.rolling(104, min_periods=52).var()).shift(2)
    return b * hx
CAB = {"Japan": ["5801.T", "5802.T", "5803.T", "5805.T"], "Korea": ["001440.KS", "000500.KS", "229640.KS", "006260.KS"],
       "Taiwan": ["1605.TW", "1609.TW", "1612.TW", "1608.TW"], "China": ["600487.SS", "600522.SS", "600869.SS", "600973.SS", "603606.SS", "002276.SZ", "002203.SZ"],
       "India": ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS"], "Europe": ["NKT.CO", "PRY.MI", "NEX.PA"],
       "South Africa": ["RLO.JO"], "USA": ["BDC", "MLI"],
       "Indonesia": ["SCCO.JK", "KBLI.JK", "VOKS.JK", "JECC.JK"], "Greece (Cenergy)": ["CENER.BR"]}
RET = {}
for c, tks in CAB.items():
    legs = []
    for tk in tks:
        r = (fwd(tk) - hedge(tk)).loc["2013-01-01":].clip(-0.5, 0.5).reindex(idxW); RET[tk] = r; legs.append(r)
    L = pd.concat(legs, axis=1); RET["basket " + c] = L.mean(axis=1).where(L.notna().sum(axis=1) >= min(2, len(tks)))
# ------------------------------------------------------------ the fixed rule
def pnl(x, inst, tr="chg8", sm=4, hold=8, dr=1):
    z = ps.transforms(x)[tr]; z = z.rolling(sm, min_periods=1).mean() if sm > 1 else z
    zt = T.to_trade_dates(z, 1).reindex(idxW).values
    raw = np.where(np.isnan(zt), np.nan, np.sign(zt)); raw = pd.Series(raw).rolling(hold, min_periods=1).mean().values if hold > 1 else raw
    r = RET[inst]; vol = T.past_vol(r).values
    w = np.nan_to_num(np.clip(np.nan_to_num(raw) * (0.10 / vol), -1, 1)); w[~r.notna().values] = 0
    p = dr * w * r.fillna(0).values - 4e-4 * np.abs(np.diff(w, prepend=0))
    return p, w
def shs(p):
    p = p[p != 0]
    return np.nan if len(p) < 40 else p.mean() / p.std() * np.sqrt(52)
def n_positions(w): s = np.sign(np.round(w, 6)); return int(((s != 0) & (s != np.roll(s, 1))).sum())
if __name__ == "__main__":
    # pre-registered pairs: Chile/Peru signals on every country's cable makers; domestic supply on its own cable makers
    PAIRS = [(s, "basket " + c) for s in ["Americas (candidate)", "Chile+Peru, 8 plants", "New Chilean plants only"] for c in CAB]
    PAIRS += [("China", "basket China"), ("India", "basket India"), ("South Korea", "basket Korea"), ("Europe + Ronnskar", "basket Europe"),
              ("Zambia + Namibia", "basket South Africa"), ("USA (Miami)", "basket USA"), ("Australia", "basket Japan"), ("Philippines", "basket Japan"),
              ("Indonesia", "basket Indonesia"), ("Bulgaria (Pirdop)", "basket Greece (Cenergy)"), ("Japan", "basket Japan"),
              ("Poland (KGHM)", "basket Europe"), ("Germany (Hamburg)", "basket Europe")]
    PAIRS = [q for q in PAIRS if q[0] in SIG]
    PAIRS += [(s, tk) for s in ["Americas (candidate)", "Chile+Peru, 8 plants"] for c in CAB for tk in CAB[c] if c != "Japan"]
    rng = np.random.default_rng(7); SH = [int(rng.integers(52, 400)) for _ in range(300)]
    def roll(x, sh): return pd.Series(np.roll(x.values, sh), index=x.index)
    rows = []
    for s, inst in PAIRS:
        x = SIG[s]; p, w = pnl(x, inst); ok = RET[inst].notna().values & (p != 0)
        pl = np.array([shs(pnl(roll(x, sh), inst)[0]) for sh in SH])
        nb = [shs(pnl(x, inst, tr, sm, h)[0]) for tr in ["chg4", "chg8", "chg13"] for sm in [1, 4] for h in [4, 8, 13]]
        rows.append(dict(signal=s, instrument=inst, sharpe=shs(p), sharpe_2013_19=shs(p[idxW < "2020"]), sharpe_2020_26=shs(p[idxW >= "2020"]),
                         placebo_p=float(np.nanmean(pl >= shs(p))), placebo_median=float(np.nanmedian(pl)), neighbours_positive=float(np.nanmean(np.array(nb) > 0)),
                         positions=n_positions(w), weeks=int(ok.sum()), first=str(idxW[ok][0].date()) if ok.any() else ""))
    R = pd.DataFrame(rows); R.to_csv(OUTC + "cable_search_results.csv", index=False)
    pd.set_option("display.width", 250)
    say("[baskets]\n" + R[R.instrument.str.startswith("basket")].round(2).to_string(index=False))
    say("[single stocks, Chile/Peru signals]\n" + R[~R.instrument.str.startswith("basket")].round(2).sort_values("sharpe", ascending=False).to_string(index=False))
    # family control: best basket Sharpe among non-Japanese pairs vs the same maximum on placebo signals
    fam = [(s, i) for s, i in PAIRS if i.startswith("basket") and i != "basket Japan"]
    real = max(shs(pnl(SIG[s], i)[0]) for s, i in fam)
    plmax = [np.nanmax([shs(pnl(roll(SIG[s], sh), i)[0]) for s, i in fam]) for sh in SH[:200]]
    say(f"[family] best non-Japanese basket pair Sharpe {real:.2f}; placebo maximum median {np.median(plmax):.2f}, share >= real {np.mean(np.array(plmax) >= real):.3f}")
    open(OUTC + "cable_search_summary.txt", "w").write("\n".join(lines) + "\n")
    # ------------------------------------------------------------ how independent are the best pairs from the candidate?
    cand, _ = pnl(SIG["Americas (candidate)"], "basket Japan")
    for s, i in [("Americas (candidate)", "basket Korea"), ("Chile+Peru, 8 plants", "basket Korea"), ("New Chilean plants only", "basket Korea"),
                 ("Americas (candidate)", "basket India"), ("Chile+Peru, 8 plants", "basket Europe"), ("Chile+Peru, 8 plants", "basket Japan")]:
        if s not in SIG: continue
        p, _ = pnl(SIG[s], i); m = (p != 0) & (cand != 0)
        say(f"[independence] {s} -> {i}: correlation with the candidate {np.corrcoef(p[m], cand[m])[0, 1]:.2f}; "
            f"half candidate + half this pair: Sharpe {shs((p + cand) / 2):.2f} (candidate alone {shs(cand):.2f})")
    open(OUTC + "cable_search_summary.txt", "w").write("\n".join(lines) + "\n")
