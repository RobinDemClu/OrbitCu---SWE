"""Frozen instrument check for fast_signal_test.py: Japanese cable basket vs Nikkei on Monday prices (the frozen rule's instrument),
for the variants saved in fast_signal/fast_variants_share.csv. Usage: python scripts/fast_signal_monday.py"""
import os,sys,numpy as np,pandas as pd
HERE="scripts"; __file__="scripts/trading_search_candidate_robust.py"
src=open("scripts/trading_search_candidate_robust.py").read().split("# 1. neighbourhood")[0]
exec(compile(src,"r","exec"))
X=pd.read_csv("/mnt/project-files/data/trading/cable_search/fast_signal/fast_variants_share.csv",index_col=0,parse_dates=True)
for c,lag in [("F0",1),("F0n",0),("H",0),("C56",0),("C56a",0),("C28a",0)]:
    x=X[c] if c!="F0n" else X["F0"]
    p,_=strat(zsig(x,lag=lag)); print(c,lag,round(sh(p),2),round(sh(p[:'2019']),2),round(sh(p['2020':]),2))
