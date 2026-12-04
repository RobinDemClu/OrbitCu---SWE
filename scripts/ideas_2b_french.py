"""Idea 2, second part (4 Dec 2026, exploratory): regression of each leg's weekly P&L on Kenneth French factors
(Japan 5 factors + momentum for the Japanese leg; Asia Pacific ex Japan for Korea; Emerging markets, monthly, for India
and for the portfolio at monthly frequency). Daily factors are summed over the same Friday-to-Friday weeks as the
strategy's returns. Also: does sign(z) time the factors (frozen rule applied to each factor return)?
Input: data/trading/ideas_2026-12-04/*_CSV.zip (downloaded from the Kenneth French Data Library).
Output: ideas_2026-12-04/idea2b_french_summary.txt."""
import os, io, zipfile, re, numpy as np, pandas as pd, ideas_common as c
say = c.Log("idea2b_french_summary.txt"); RAW = os.path.join(c.HERE, "..", "data", "trading", "ideas_2026-12-04")
def read_zip(name, daily=True):
    z = zipfile.ZipFile(os.path.join(RAW, name)); txt = z.read(z.namelist()[0]).decode("latin-1").splitlines()
    i = next(k for k, l in enumerate(txt) if re.match(r"^\s*,", l) or l.lower().lstrip().startswith(",mkt") or ("Mkt-RF" in l or "WML" in l or "Mom" in l) and "," in l)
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
    """Sum of daily returns over (Friday of week m, Friday of week m+1], indexed by Monday m (as fwd())."""
    lab = (d.index - pd.to_timedelta((d.index.weekday - 4) % 7, unit="D"))  # Friday ending the week (on or after... )
    lab = d.index + pd.to_timedelta((4 - d.index.weekday) % 7, unit="D")     # the Friday on/after each day
    w = d.groupby(lab).sum(); w.index = w.index - pd.Timedelta(days=11)        # Friday m+1 -> Monday m
    return w.reindex(c.idxW)
def ols(y, X):
    dd = pd.concat([y.rename("y"), X], axis=1).dropna(); yv, Xv = dd.y.values, dd.drop(columns="y").values
    X1 = np.column_stack([np.ones(len(Xv)), Xv]); b = np.linalg.lstsq(X1, yv, rcond=None)[0]; e = yv - X1 @ b; n = len(yv); L = 8
    Xi = np.linalg.inv(X1.T @ X1); S = (X1 * e[:, None]).T @ (X1 * e[:, None]) / n
    for l in range(1, L + 1):
        G = (X1[l:] * e[l:, None]).T @ (X1[:-l] * e[:-l, None]) / n; S += (1 - l / (L + 1)) * (G + G.T)
    V = n * Xi @ S @ Xi; return b, b / np.sqrt(np.diag(V)), 1 - e.var() / yv.var(), n, list(dd.columns[1:])
P0 = c.P0.loc[c.WIN]
sets = {"JP": ("Japan_5_Factors_Daily_CSV.zip", "Japan_Mom_Factor_Daily_CSV.zip"),
        "KR": ("Asia_Pacific_ex_Japan_5_Factors_Daily_CSV.zip", "Asia_Pacific_ex_Japan_Mom_Factor_Daily_CSV.zip")}
for lg, (f5, fm) in sets.items():
    if not os.path.exists(os.path.join(RAW, f5)): say(f"{lg}: {f5} missing"); continue
    F = read_zip(f5).join(read_zip(fm), how="left"); F = F.drop(columns=[k for k in F if k.upper() == "RF"])
    Fw = weekly(F); say(f"{lg}: factors {list(Fw.columns)}, daily {F.index[0]:%Y-%m-%d} .. {F.index[-1]:%Y-%m-%d}")
    b, t, r2, n, cols = ols(P0[lg], Fw.loc[c.WIN])
    say(f"  {lg} leg on factors: alpha {b[0]*5200:+.2f}%/yr (t {t[0]:.2f}); " + ", ".join(f"{k} {bb:+.3f} (t {tt:.1f})" for k, bb, tt in zip(cols, b[1:], t[1:])) + f"; R2 {r2:.3f}, n {n}")
    b, t, r2, n, cols = ols(P0["EW"], Fw.loc[c.WIN]); say(f"  EW portfolio on the same factors: alpha {b[0]*5200:+.2f}%/yr (t {t[0]:.2f}); R2 {r2:.3f}")
    for k in Fw:
        p, w = c.run(c.x0, lg, r=Fw[k]); say(f"    frozen rule applied to factor {k:7s}: SR {c.sr(p.loc[c.WIN]):5.2f}")
    # timing check: P&L regressed on factor returns interacted with the leg's own position sign
    _, wl = c.run(c.x0, lg); X = Fw.loc[c.WIN].mul(np.sign(wl.loc[c.WIN]), axis=0).add_suffix(" x sign(w)")
    b, t, r2, n, cols = ols(P0[lg], X); say(f"  {lg} on factor-timing returns: alpha {b[0]*5200:+.2f}%/yr (t {t[0]:.2f}); " + ", ".join(f"{k} {bb:+.3f} (t {tt:.1f})" for k, bb, tt in zip(cols, b[1:], t[1:])) + f"; R2 {r2:.3f}")
# India / portfolio: emerging markets factors are monthly
if os.path.exists(os.path.join(RAW, "Emerging_5_Factors_CSV.zip")):
    F = read_zip("Emerging_5_Factors_CSV.zip", daily=False).join(read_zip("Emerging_MOM_Factor_CSV.zip", daily=False), how="left")
    F = F.drop(columns=[k for k in F if k.upper() == "RF"]); F.index = F.index.to_period("M")
    Pm = c.P0.loc[c.WIN].copy(); Pm.index = (Pm.index + pd.Timedelta(days=11)).to_period("M"); Pm = Pm.groupby(level=0).sum()
    for lg in ["IN", "EW"]:
        b, t, r2, n, cols = ols(Pm[lg], F.reindex(Pm.index))
        say(f"  {lg} monthly on Emerging factors: alpha {b[0]*1200:+.2f}%/yr (t {t[0]:.2f}); " + ", ".join(f"{k} {bb:+.3f} (t {tt:.1f})" for k, bb, tt in zip(cols, b[1:], t[1:])) + f"; R2 {r2:.3f}, n {n}")
say.save()
