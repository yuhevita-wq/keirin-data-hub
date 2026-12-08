#!/usr/bin/env python3
"""Reproduce the V10 trifecta applicability gate using the saved race-level artifact."""
import sys,zipfile,json
from pathlib import Path
import pandas as pd
import numpy as np
from threadpoolctl import threadpool_limits
from loto_keirin_v10_gate import build,columns,measure
def main():
    src,results,summary=sys.argv[1:4]
    parts=[]
    for x in pd.read_csv(src,compression="gzip",chunksize=15000,low_memory=False,dtype={"race_id":str,"date":str,"shape":str}):
        parts.append(x[x.model.eq("v4_s5_residual")])
    d=pd.concat(parts,ignore_index=True).sort_values(["date","race_id"]).reset_index(drop=True)
    fs=columns(d)
    d["year"]=d.date.str[:4].astype(int)
    work=d[d.ev1_tickets>0].copy()
    work["label"]=work.y_ev1_return/work.ev1_tickets-1.
    tr=work[work.year<2026];te=work[work.year==2026].copy()
    assert tr.date.max()<te.date.min()
    m=build(fs,"hgb")
    weights=tr.ev1_tickets.to_numpy(float);weights/=weights.mean()
    with threadpool_limits(limits=2):
        m.fit(tr[fs],tr.label,histgradientboostingregressor__sample_weight=weights)
        te["pred"]=m.predict(te[fs])
    old=pd.read_csv(summary,dtype={"period":str})
    old=old[(old.model=="v4_s5_residual")&(old.target=="return")&(old.train_rule=="ev1")&(old.learner=="hgb")&(old.period=="2026")&(old.gate=="positive")&(old.eval_rule=="ev1")].set_index("side")
    for side,mask in (("pass",te.pred>0),("reject",te.pred<=0)):
        a=measure(te,mask,"ev1")
        print("REPRO",side,json.dumps(a),flush=True)
        for k in ("races","active","tickets","hits","return_units"):
            assert np.isclose(a[k],old.loc[side,k]),(side,k,a[k],old.loc[side,k])
    race=pd.read_csv(results,compression="gzip",dtype={"race_id":str}).set_index("race_id")
    selected=[]
    for side,mask in (("pass",te.pred>0),("reject",te.pred<=0)):
        a=te[mask & (te.y_ev1_hit==1)].sort_values(["pred","date","race_id"])
        # Prespecified quantiles; selection does not depend on the observed results.
        for frac in (.25,.5,.75):
            r=a.iloc[round((len(a)-1)*frac)].to_dict()
            r.update(race.loc[r["race_id"]].to_dict());r["side"]=side;r["quantile"]=frac
            fields=["side","quantile","race_id","date","class","stage","shape","composition","podium","payouts_json","pred","prior_exact","prior_shape_stage","market_max","market_top3","support_zero","support_lt5","distance_market","band_distance","ev1_tickets","ev1_mass","ev1_mean_odds","ev1_mean_ev","y_ev1_hit","y_ev1_return"]
            r={k:r.get(k) for k in fields}
            selected.append(r);print("EXAMPLE",json.dumps(r,ensure_ascii=False,default=str),flush=True)
    Path("hit_examples.json").write_text(json.dumps(selected,ensure_ascii=False,indent=2,default=str))
    print("REPRODUCTION_OK",flush=True)
if __name__=="__main__":main()
