#!/usr/bin/env python3
"""V11 applicability audit: repaired probability variants, chronological out-of-year meta-models.
Historical final-price data only. No change to ticket generation, no fixed ticket counts.
"""
import csv,json,sys,math
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder,StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import Ridge
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

CATS=["class","stage","shape"]
META={"race_id","date","model"}
RULES=("ev1","ev20_40")
MIN_RACES=200
MIN_TICKETS=500
def columns(df):
    return [c for c in df if c not in META and not c.startswith("y_")]
def build(features,kind):
    numeric=[c for c in features if c not in CATS]
    pre=ColumnTransformer([("cat",OneHotEncoder(handle_unknown="ignore",sparse_output=False),CATS),("num",StandardScaler(),numeric)])
    model=Ridge(alpha=30) if kind.startswith("ridge") else HistGradientBoostingRegressor(max_iter=80,max_leaf_nodes=15,min_samples_leaf=80,l2_regularization=5.,early_stopping=False,random_state=31)
    return make_pipeline(pre,model)
def measure(d,mask,rule):
    a=d.loc[mask]
    n=len(a)
    t=float(a[rule+"_tickets"].sum())
    h=float(a["y_"+rule+"_hit"].sum())
    r=float(a["y_"+rule+"_return"].sum())
    active=int((a[rule+"_tickets"]>0).sum())
    return dict(races=n,active=active,tickets=int(t),hits=int(h),return_units=r,roi=r/t if t else None,hit_rate=h/active if active else None,advantage=float(a.y_advantage.mean()) if n else None,band_advantage=float(a.y_band_advantage.mean()) if n else None)
def cutoff(dev,target,rule):
    # Select a cutoff using strictly prior out-of-year predictions.
    # Stable sign in each of 2023, 2024 and 2025; maximize coverage rather than peak historical return.
    if not {2023,2024,2025}.issubset(set(dev.year)):return None
    a=dev[dev.year.isin([2023,2024,2025])]
    values=a.pred.to_numpy()
    if not len(values):return None
    candidates=np.unique(np.r_[0.,np.quantile(values,np.linspace(0,0.95,20))])
    best=None
    for cut in candidates:
        ok=True
        for y in (2023,2024,2025):
            dy=a[a.year==y];z=measure(dy,dy.pred>cut,rule)
            if z["races"]<MIN_RACES:ok=False;break
            if target=="advantage":
                if z["advantage"] is None or z["advantage"]<=0:ok=False;break
            else:
                if z["tickets"]<MIN_TICKETS or z["roi"] is None or z["roi"]<=1:ok=False;break
        if ok:
            n=int((a.pred>cut).sum())
            if best is None or n>best[0]:best=(n,float(cut))
    return None if best is None else best[1]
def test():
    x=pd.DataFrame({"race_id":["a"],"date":["2025-01-01"],"model":["m"],"class":["A"],"stage":["s"],"shape":["3-2-2"],"x":[1],"y_advantage":[1]})
    assert columns(x)==["class","stage","shape","x"]
    assert not any(c.startswith("y_") for c in columns(x))
    assert cutoff(pd.DataFrame({"year":[2025]}),"advantage","ev1") is None
def main():
    test()
    path=Path(sys.argv[1]);out=path.parent
    df=pd.read_csv(path,low_memory=False,dtype={"race_id":str,"date":str,"shape":str})
    fs=columns(df);assert set(CATS)<=set(fs);assert not any(c.startswith("y_") for c in fs)
    assert not df.duplicated(["race_id","model"]).any()
    df["year"]=df.date.str[:4].astype(int)
    assert np.isfinite(df[[c for c in fs if c not in CATS]].to_numpy(dtype=float)).all()
    summary=[];selection=[];diagnostics=[]
    for base,d in df.groupby("model",sort=True):
        d=d.sort_values(["date","race_id"]).reset_index(drop=True)
        for target,rule in [("advantage","ev1"),("return","ev1"),("return","ev20_40")]:
            # A return target uses exactly the frozen V9 candidate set, and weights each
            # race by its number of candidates to estimate return per unit of stake.
            if target=="return":
                work=d[d[rule+"_tickets"]>0].copy()
                work["label"]=work["y_"+rule+"_return"]/work[rule+"_tickets"]-1.
            else:
                work=d.copy();work["label"]=work.y_advantage
            for kind in (("ridge","hgb") if target=="advantage" else ("ridge","hgb","ridge_robust","hgb_robust")):
                oof=[]
                for year in (2023,2024,2025,2026):
                    tr=work[work.year<year];te=work[work.year==year].copy()
                    if len(tr)<500 or len(te)<100:continue
                    assert tr.date.max()<te.date.min()
                    m=build(fs,kind);kw={}
                    if target=="return":
                        weights=tr[rule+"_tickets"].to_numpy(float)
                        weights/=weights.mean()
                        kw[("ridge" if kind.startswith("ridge") else "histgradientboostingregressor")+"__sample_weight"]=weights
                    train_label=tr.label.to_numpy(copy=True)
                    if kind.endswith("_robust"):
                        wins=train_label[train_label>-1]
                        if len(wins):
                            cap=float(np.quantile(wins,.95))
                            train_label=np.minimum(train_label,cap)
                    with threadpool_limits(limits=2):
                        m.fit(tr[fs],train_label,**kw)
                        te["pred"]=m.predict(te[fs])
                    oof.append(te[["race_id","date","year","pred","label","y_advantage","y_band_advantage",*[c for r in RULES for c in (r+"_tickets","y_"+r+"_hit","y_"+r+"_return")]]])
                    print("FIT",base,target,rule,kind,year,len(tr),len(te),flush=True)
                if not oof:continue
                oof=pd.concat(oof,ignore_index=True)
                dev=oof[oof.year<2026];hold=oof[oof.year==2026]
                cut=cutoff(dev,target,rule)
                selection.append(dict(model=base,target=target,rule=rule,learner=kind,cutoff=cut,qualified=cut is not None))
                # Zero is pre-specified; the dev-qualified cutoff is frozen before 2026.
                # Retrospective dev results from the chosen cutoff are explicitly marked.
                gates=[("all",None),("positive",0.)]
                if cut is not None:gates.append(("dev_qualified",cut))
                for y,part in [(str(y),oof[oof.year==y]) for y in (2023,2024,2025,2026)]+[("2023-25",dev[dev.year>=2023])]:
                    if part.empty:continue
                    for name,threshold in gates:
                        mask=np.ones(len(part),dtype=bool) if threshold is None else part.pred>threshold
                        for side,flag in [("pass",mask),("reject",~mask)]:
                            if name=="all" and side=="reject":continue
                            for eval_rule in RULES:
                                z=measure(part,flag,eval_rule)
                                summary.append(dict(model=base,target=target,train_rule=rule,learner=kind,period=y,gate=name,side=side,eval_rule=eval_rule,cutoff=threshold,coverage=z["races"]/len(part),**z))
                # Test-set calibration of the gate score in bins defined by prior years, not 2026.
                if len(dev) and len(hold):
                    bins=np.unique(np.r_[-np.inf,np.quantile(dev.pred,[.2,.4,.6,.8]),np.inf])
                    for lo,hi in zip(bins[:-1],bins[1:]):
                        mask=(hold.pred>lo)&(hold.pred<=hi)
                        if mask.any():
                            z=measure(hold,mask,rule)
                            diagnostics.append(dict(model=base,target=target,rule=rule,learner=kind,lower=lo,upper=hi,mean_score=float(hold.loc[mask,"pred"].mean()),**z))
    res=pd.DataFrame(summary);res.to_csv(out/"gate_summary.csv",index=False)
    pd.DataFrame(selection).to_csv(out/"gate_selection.csv",index=False)
    pd.DataFrame(diagnostics).to_csv(out/"gate_calibration_2026.csv",index=False)
    if res.empty:raise RuntimeError("No completed gate tests")
    print("GATE_QUALIFIED",json.dumps([x for x in selection if x["qualified"]],ensure_ascii=False),flush=True)
    h=res[(res.period=="2026")&(res.side=="pass")&(res.train_rule==res.eval_rule)&(res.races>=MIN_RACES)]
    for target in ("advantage","return"):
        a=h[(h.target==target)&(h.gate!="all")]
        if target=="return":a=a[a.tickets>=MIN_TICKETS]
        for _,row in a.sort_values("advantage" if target=="advantage" else "roi",ascending=False).head(8).iterrows():
            print("GATE_RESULT",json.dumps(row.to_dict(),ensure_ascii=False,default=str),flush=True)
    print("AUDIT_GATE",json.dumps({"rows":len(df),"models":int(df.model.nunique()),"feature_count":len(fs),"features":fs,"no_outcome_inputs":True,"minimum_dev_races_each_year":MIN_RACES,"minimum_dev_tickets_each_year":MIN_TICKETS,"note":"Final odds only. 2026 archive was examined previously, not untouched. Cutoffs selected on 2023-25 OOF only. Robust variants clip training positive return labels at their past-only 95th percentile; actual outcomes never clipped in evaluation. No production deployment."}),flush=True)
if __name__=="__main__":
    if sys.argv[1:]==["--selftest"]:test();print("SELFTEST_OK")
    else:main()
