"""Additional checks for the three-country cable-maker portfolio, asked by the review of the quant note (2 Dec 2026).
Exploratory, not in the report. Reuses the definitions of cable_quant_stats.py (same legs, rule and sample).
Checks: Kamoa contribution (Kamoa removed from the strategy on 2 Dec 2026); event-time returns after signal changes; delay 0-6 weeks; fixed-membership baskets and
per-stock results; drift vs timing decomposition; implementation case (Korean short ban, no Indian shorts, higher
costs, borrow fee); incremental country placebo (Japan on the real signal); deflated Sharpe at the search count;
per-decision t-statistic; two-leg portfolios; power of the frozen evaluation criteria; long-or-flat variant.
Usage: CABLE_WORK=<dir> python cable_quant_extra.py"""
import os, importlib.util, numpy as np, pandas as pd
from scipy.stats import norm, skew, kurtosis
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "cable_quant_stats.py")).read().split('say(f"[sample]')[0]
exec(compile(src, "cable_quant_stats_defs", "exec"))
lines = []
def say(s=""): print(s, flush=True); lines.append(s)
idx = P.index; real = sr(P.EW)
say(f"[sample] {len(P)} weeks {idx[0]:%Y-%m-%d} to {idx[-1]:%Y-%m-%d}; EW SR {real:.2f}")

say("\n== A. Kamoa (DR Congo): in the predefined Chile-Peru-DR Congo group of the search from its first anode (29 Dec 2025), removed from the strategy")
st_, k_ = cs.st, cs.k
def share_ids(ids):
    m = st_.site_id.isin(ids); mk = k_.site_id.isin(ids); g = k_[mk].groupby("week_end")[["run", "cap"]].sum(); tot = st_[m].groupby("week_end").cap.sum()
    return (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index))
three = ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]; s3 = share_ids(three).reindex(x0.index)
sA = cs.AM_WITH_KAMOA.reindex(x0.index)
d = (x0 - sA).abs(); diff = d[d > 1e-9].index; nan_diff = x0.index[x0.isna() != sA.isna()]
say(f"   weeks where the signals differ in value: {len(diff)} ({diff.min():%Y-%m-%d} to {diff.max():%Y-%m-%d})" if len(diff) else "   no value difference")
say(f"   weeks where one is missing and not the other: {len(nan_diff)}" + (f" ({nan_diff.min():%Y-%m-%d} to {nan_diff.max():%Y-%m-%d})" if len(nan_diff) else ""))
QA, WA, _ = port(sA); QA = QA.loc[idx]
say(f"   EW SR with Kamoa {sr(QA.EW):.2f} (without, the strategy: {sr(P.EW):.2f}); Kamoa's effect on the cumulative return {100*(QA.EW.sum()-P.EW.sum()):+.2f} pts, of which 2026 {100*(QA.EW.loc['2026'].sum()-P.EW.loc['2026'].sum()):+.2f}, 2025 {100*(QA.EW.loc['2025'].sum()-P.EW.loc['2025'].sum()):+.2f}")
say(f"   legs with Kamoa JP {sr(QA.JP):.2f} KR {sr(QA.KR):.2f} IN {sr(QA.IN):.2f}; without JP {sr(P.JP):.2f} KR {sr(P.KR):.2f} IN {sr(P.IN):.2f}")
say(f"   EW SR to end-2025 with/without Kamoa: {sr(QA.EW.loc[:'2025']):.2f} / {sr(P.EW.loc[:'2025']):.2f}; 2026 (%) with Kamoa: " + ", ".join(f"{c} {QA[c].loc['2026'].sum()*100:.1f}" for c in ["JP", "KR", "IN", "EW"]) + "; without: " + ", ".join(f"{c} {P[c].loc['2026'].sum()*100:.1f}" for c in ["JP", "KR", "IN", "EW"]))

say("\n== B. Event time: mean basket-minus-index return, signed by the new direction, after each change of sign of z")
zs = ps.transforms(x0)["chg8"].rolling(4, min_periods=1).mean(); zs = np.sign(T.to_trade_dates(zs, 0).reindex(idxW))
ch = zs[(zs != zs.shift()) & zs.notna() & zs.shift().notna() & (zs != 0)]; ch = ch.loc[idx[0]:idx[-1]]
say(f"   {len(ch)} changes of direction to +1/-1 (Monday after the Sunday status)")
H = 27; ev = {c: [] for c in LEGS}
for t, sgn in ch.items():
    pos = idxW.get_loc(t)
    for c in LEGS:
        r = RET[c].iloc[pos:pos + H].values
        if len(r) == H and not np.isnan(r).any(): ev[c].append(sgn * r)
for c in LEGS: ev[c] = np.array(ev[c])
allev = np.vstack([ev[c] for c in LEGS]); m = allev.mean(0) * 100; cum = np.cumsum(m)
se = allev.std(0) / np.sqrt(len(allev)) * 100
say(f"   week after change (0 = first Monday): mean signed return in percent (all legs pooled, n={len(allev)}), cumulative")
for h in range(H): say(f"   {h:2d} {m[h]:+.3f} (se {se[h]:.3f})  cum {cum[h]:+.2f}  | JP {np.cumsum(ev['JP'].mean(0))[h]*100:+.2f} KR {np.cumsum(ev['KR'].mean(0))[h]*100:+.2f} IN {np.cumsum(ev['IN'].mean(0))[h]*100:+.2f}")
cse = np.cumsum(allev, axis=1).std(0) / np.sqrt(len(allev)) * 100
pd.DataFrame({"week": range(H), "pooled_cum": cum, "pooled_cum_se": cse, "JP": np.cumsum(ev["JP"].mean(0)) * 100, "KR": np.cumsum(ev["KR"].mean(0)) * 100, "IN": np.cumsum(ev["IN"].mean(0)) * 100}).round(3).to_csv(cs.OUTC + "three_country_event_time.csv", index=False)

say("\n== C. Delay")
for dl in [0, 1, 2, 3, 4, 5, 6]:
    Qd, _, _ = port(x0, delay=dl); say(f"   decision applied {dl} week(s) after the Sunday status: EW SR {sr(Qd.EW.loc[idx]):.2f} (JP {sr(Qd.JP.loc[idx]):.2f})")

say("\n== D. Basket membership")
for c, tks in LEGS.items():
    for t in tks:
        r = (cs.fwd(t) - cs.fwd(cs.home(t))).loc["2013-01-01":].clip(-.5, .5).reindex(idxW); RET["_" + t] = r
        p, w, _ = run(x0, "_" + t); fv = r.first_valid_index()
        say(f"   {c} {t:13s} first price {fv:%Y-%m}; single-stock leg SR {sr(p.loc[idx]):.2f}")
    early = [t for t in tks if RET["_" + t].first_valid_index() <= idx[0]]
    if len(early) < len(tks) and len(early) >= 2:
        add(c + "_fixed", early); p, w, _ = run(x0, c + "_fixed")
        say(f"   {c} fixed membership ({', '.join(early)}): SR {sr(p.loc[idx]):.2f}, 2014-19 {sr(p.loc[idx][:'2019']):.2f}, 2020-26 {sr(p.loc[idx]['2020':]):.2f}")
RET["_5805"] = (cs.fwd("5805.T") - cs.fwd("^N225")).loc["2013-01-01":].clip(-.5, .5).reindex(idxW)
say(f"   Japan SWCC 5805.T (not in the search universe, used as a check): single-stock SR {sr(run(x0, '_5805')[0].loc[idx]):.2f}")
add("JP4", ["5801.T", "5802.T", "5803.T", "5805.T"]); say(f"   Japan with SWCC added (4 stocks): SR {sr(run(x0, 'JP4')[0].loc[idx]):.2f}")

say("\n== E. Drift versus timing: sum of w*r = T*mean(w)*mean(r) + T*cov(w,r) (gross of costs)")
for c in LEGS:
    w = W[c].values; r = RET[c].loc[idx].fillna(0).values; n = len(w)
    tot = (w * r).sum(); drift = n * w.mean() * r.mean(); timing = tot - drift
    say(f"   {c}: gross total {tot*100:+.1f}%, drift part {drift*100:+.1f}%, timing part {timing*100:+.1f}%; mean weight {w.mean():+.3f}")

say("\n== F. Implementation case")
ban = (idxW >= pd.Timestamp("2023-11-06")) & (idxW <= pd.Timestamp("2025-03-30"))
def impl(costs={"JP": 10e-4, "KR": 40e-4, "IN": 40e-4}, borrow=0.03, kr_ban=True, in_short=False):
    out = {}
    for c in LEGS:
        _, w, _ = run(x0, c); w = w.copy()
        if c == "KR" and kr_ban: w[ban & (w.values < 0)] = 0
        if c == "IN" and not in_short: w[w < 0] = 0
        r = RET[c].fillna(0); p = w * r - costs[c] * w.diff().abs().fillna(0) - borrow / 52 * w.clip(upper=0).abs() * (c != "JP")
        out[c] = p.loc[idx]
    Q = pd.DataFrame(out); Q["EW"] = Q.mean(axis=1); return Q
for lbl, kw in [("base 4 bp everywhere, all shorts", dict(costs={"JP": 4e-4, "KR": 4e-4, "IN": 4e-4}, borrow=0, kr_ban=False, in_short=True)),
                ("Korean ban applied only", dict(costs={"JP": 4e-4, "KR": 4e-4, "IN": 4e-4}, borrow=0, kr_ban=True, in_short=True)),
                ("JP 10 bp, KR/IN 40 bp, borrow 3%/yr, Korean ban, no Indian shorts", {}),
                ("JP 20 bp, KR/IN 80 bp, borrow 5%/yr, Korean ban, no Indian shorts", dict(costs={"JP": 20e-4, "KR": 80e-4, "IN": 80e-4}, borrow=0.05))]:
    Q = impl(**kw); say(f"   {lbl}: EW SR {sr(Q.EW):.2f}, {Q.EW.mean()*5200:.2f}%/yr | JP {sr(Q.JP):.2f} KR {sr(Q.KR):.2f} IN {sr(Q.IN):.2f}")

say("\n== G. Incremental country placebo: Japan on the real signal, best two of nine countries on rotated signals")
OTHERS = ["basket Korea", "basket Taiwan", "basket China", "basket India", "basket Europe", "basket South Africa", "basket USA", "basket Indonesia", "basket Greece (Cenergy)"]
RET["basket Korea"] = RET["KR"]; RET["basket India"] = RET["IN"]
jp_real = run(x0, "JP")[0].loc[idx]
def best2(sig):
    legs = {kk: run(sig, kk)[0].loc[idx] for kk in OTHERS}
    s = {kk: sr(v[v != 0]) for kk, v in legs.items()}; top = sorted(s, key=lambda kk: -np.nan_to_num(s[kk], nan=-9))[:2]
    return sr((jp_real + legs[top[0]] + legs[top[1]]) / 3), top
r_real, top = best2(x0); say(f"   real: picks {top}, SR {r_real:.2f}; Japan alone {sr(jp_real):.2f}")
rg = np.random.default_rng(41); PL = []
for _ in range(300): PL.append(best2(pd.Series(np.roll(x0.values, int(rg.integers(52, 520))), index=x0.index))[0])
PL = np.array(PL); say(f"   300 placebos: median {np.nanmedian(PL):.2f}, 95th pct {np.nanpercentile(PL,95):.2f}, max {np.nanmax(PL):.2f}; share >= real {np.nanmean(PL >= r_real):.3f}")
say(f"   two other countries added to Japan, best of nine on placebo signals, gain over Japan alone: median {np.nanmedian(PL)-sr(jp_real):+.2f}, real {r_real-sr(jp_real):+.2f}")

say("\n== H. Deflated Sharpe ratio at the search count (spread of trial Sharpes from the 18,432-strategy search)")
S = pd.read_csv(ps.D + "trading/search_2013_2026.csv"); sd_ann = S.sharpe_all.std()
def dsr(r, N):
    r = np.asarray(r); s = r.mean() / r.std(); g3, g4 = skew(r), kurtosis(r, fisher=False); sd = sd_ann / np.sqrt(52)
    e = sd * ((1 - 0.5772) * norm.ppf(1 - 1 / N) + 0.5772 * norm.ppf(1 - 1 / (N * np.e)))
    return norm.cdf((s - e) * np.sqrt(len(r) - 1) / np.sqrt(1 - g3 * s + (g4 - 1) / 4 * s ** 2)), e * np.sqrt(52)
for N in [69, 1280, 18432]:
    a, e1 = dsr(P.JP.values, N); b, _ = dsr(P.EW.values, N)
    say(f"   N {N:6d}: expected best Sharpe under the null {e1:.2f}; DSR Japan {a:.3f}, portfolio {b:.3f}")
say(f"   (spread of trial Sharpes {sd_ann:.2f})")

say("\n== I. Per-decision t-statistic (P&L summed over each decision period)")
zd = np.sign(T.to_trade_dates(ps.transforms(x0)["chg8"].rolling(4, min_periods=1).mean(), 1).reindex(idxW)).loc[idx].replace(0, np.nan).ffill()
say(f"   changes between positive and negative z (zero or undefined weeks carried with the previous direction): {int(((zd != zd.shift()) & zd.notna() & zd.shift().notna()).sum())}")
dec = (zd != zd.shift()).cumsum(); g = P.EW.groupby(dec.values).sum(); g = g[g != 0]
say(f"   {len(g)} decision periods with P&L; mean {g.mean()*100:.2f}%, t {g.mean()/g.std()*np.sqrt(len(g)):.2f}, share positive {np.mean(g>0):.0%}")
gj = P.JP.groupby(dec.values).sum(); gj = gj[gj != 0]; say(f"   Japan: {len(gj)} periods, t {gj.mean()/gj.std()*np.sqrt(len(gj)):.2f}, share positive {np.mean(gj>0):.0%}")

say("\n== J. Two-leg portfolios")
for a, b in [("JP", "KR"), ("JP", "IN"), ("KR", "IN")]: say(f"   {a}+{b}: SR {sr((P[a]+P[b])/2):.2f}")

say("\n== K. Power of the frozen criterion 'Sharpe > 0.5 after 104 weeks' (normal returns, se of annual Sharpe = sqrt((1+SR^2/2)/2 years))")
for t in [0, 0.3, 0.6, 1.0, 1.3]:
    se_ = np.sqrt((1 + (t / np.sqrt(52)) ** 2 / 2) / 104) * np.sqrt(52); say(f"   true SR {t:.1f}: P(observed > 0.5) {1-norm.cdf((0.5-t)/se_):.2f} (se {se_:.2f})")
for yrs in [4, 6]:
    se_ = np.sqrt(1 / (52 * yrs)) * np.sqrt(52); say(f"   over {yrs} years: se {se_:.2f}; P(>0.5 | SR 0) {1-norm.cdf(0.5/se_):.2f}; P(>0.5 | SR 1.0) {1-norm.cdf((0.5-1.0)/se_):.2f}")

say("\n== L. Long-or-flat variant (short positions set to zero, 4 bp)")
LO = {}
for c in LEGS:
    Wl = W[c].clip(lower=0); r = RET[c].loc[idx].fillna(0); LO[c] = Wl * r - 4e-4 * Wl.diff().abs().fillna(0)
LO = pd.DataFrame(LO); LO["EW"] = LO.mean(axis=1)
say(f"   EW {sr(LO.EW):.2f} | JP {sr(LO.JP):.2f} KR {sr(LO.KR):.2f} IN {sr(LO.IN):.2f}")
def lo_ew(x):
    Q, Wq, _ = port(x); out = []
    for c in LEGS:
        Wl = Wq[c].clip(lower=0).loc[idx]; r = RET[c].loc[idx].fillna(0); out.append(Wl * r - 4e-4 * Wl.diff().abs().fillna(0))
    return sr(sum(out) / 3)
rg = np.random.default_rng(5); PLO = np.array([lo_ew(pd.Series(np.roll(x0.values, int(rg.integers(52, 520))), index=x0.index)) for _ in range(200)])
say(f"   200 rotated placebos: median {np.nanmedian(PLO):.2f}, 95th pct {np.nanpercentile(PLO,95):.2f}, max {np.nanmax(PLO):.2f}; share >= real {np.mean(PLO >= sr(LO.EW)):.3f}")
say("\n== M. Conservative combination (strategy without Kamoa): JP 10 bp, KR/IN 40 bp, borrow 3%/yr, Korean ban, no Indian shorts")
Qc = impl()
say(f"   EW SR {sr(Qc.EW):.2f}, {Qc.EW.mean()*5200:.2f}%/yr, maxDD {mdd(Qc.EW.values)*100:.1f}% | JP {sr(Qc.JP):.2f} KR {sr(Qc.KR):.2f} IN {sr(Qc.IN):.2f}")
say(f"   drawdown in volatility units (base): JP {mdd(P.JP.values)/(P.JP.std()*np.sqrt(52)):.2f}, EW {mdd(P.EW.values)/(P.EW.std()*np.sqrt(52)):.2f}")
say("\n== N. Power of 'Sharpe > 0.5 after 104 weeks' with the observed fat tails: block bootstrap (L=8) of 104-week samples, 5000 draws")
rgp = np.random.default_rng(7)
for c in ["JP", "EW"]:
    r = P[c].values; base_sd = r.std()
    for t in [0.0, 0.6, 1.0]:
        rr = r - r.mean() + t * base_sd / np.sqrt(52); hits = []
        for _ in range(5000):
            i = rgp.integers(len(rr)); ix = []
            while len(ix) < 104:
                ix.append(i); i = rgp.integers(len(rr)) if rgp.random() < 1 / 8 else (i + 1) % len(rr)
            hits.append(sr(rr[np.array(ix)]) > 0.5)
        say(f"   {c}, true SR {t:.1f}: P(observed SR > 0.5) {np.mean(hits):.2f}")
say("\n== O. Signal as it runs until Kamoa gets a status: a 500 kt plant always unknown counted in the group total, over the whole history")
m3 = st_.site_id.isin(three); mk3 = k_.site_id.isin(three); g3_ = k_[mk3].groupby("week_end")[["run", "cap"]].sum(); tot3 = st_[m3].groupby("week_end").cap.sum()
sK = (g3_.run / g3_.cap).where(g3_.cap >= 0.5 * (tot3.reindex(g3_.index) + 500)).reindex(x0.index)
w0 = x0.index[(x0.index >= "2013-03-01") & (x0.index < "2025-12-29")]
say(f"   weeks with an empty share 2013-03 to 2025-12: three plants {s3.reindex(w0).isna().mean():.0%}, with an always-unknown 500 kt plant {sK.reindex(w0).isna().mean():.0%}")
QK, _, _ = port(sK); QK = QK.loc[idx]; say(f"   EW SR {sr(QK.EW):.2f} | JP {sr(QK.JP):.2f} KR {sr(QK.KR):.2f} IN {sr(QK.IN):.2f}; weeks invested (any leg) {(QK[['JP','KR','IN']] != 0).any(axis=1).mean():.0%}")
say("\n== P. A leg that stops working: its P&L replaced by the same series demeaned (same volatility, zero mean)")
dm = lambda c: P[c] - P[c].mean()
say(f"   Korea dead {sr((P.JP + dm('KR') + P.IN) / 3):.2f}; India dead {sr((P.JP + P.KR + dm('IN')) / 3):.2f}; both dead {sr((P.JP + dm('KR') + dm('IN')) / 3):.2f}")
open(cs.OUTC + "cable_quant_extra_summary.txt", "w").write("\n".join(lines) + "\n")
