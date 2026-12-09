#!/usr/bin/env python3
"""Loto: preregistered history utilization ablations.
2015-25 outcome labels only. Annual forward validation 2023-25 on ALL legal
selections, with no historical odds or payouts. Freeze probability model by
validation log loss. 2026 full final odds, official settlement, no point cap.
Confidence scores are conservative decision scores, not calibrated probabilities.
"""
import argparse,csv,gzip,hashlib,itertools,json,math
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from final_odds_audit import loadyear,REF
from loto_frozen_2026_actual_odds import rows
BETS={"trifecta":"3連単","trio":"3連複"}
PROBS=("raw","uniform5","uniform20","uniform50","uniform100","recent_weight2","recent_half","stable_geometric")
SCORES=("wilson80","wilson90","wilson95","half_min","quarter_min","rank_consistency","stable_wilson90")
METHODS=PROBS+SCORES+("validated_global","validated_support")
def band(n):return "1-4" if n<5 else "5-9" if n<10 else "10-19" if n<20 else "20-49" if n<50 else "50-99" if n<100 else "100-199" if n<200 else "200+"
from functools import lru_cache
@lru_cache(None)
def universe(cars,b):
    it=itertools.permutations(cars,3) if b=="trifecta" else itertools.combinations(cars,3)
    ss=tuple("-".join(t) for t in it)
    return ss,{s:i for i,s in enumerate(ss)}
def rank(x):
    # average tied descending rank, including zero-count legal selections
    order=np.argsort(-x,kind="stable");v=x[order]
    starts=np.r_[0,np.flatnonzero(v[1:]!=v[:-1])+1];ends=np.r_[starts[1:],len(x)]
    result=np.empty(len(x),float)
    result[order]=np.repeat((starts+ends+1)/2,ends-starts)
    return result
def wilson(p,n,z):
    return np.maximum(0,(p+z*z/(2*n)-z*np.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n))
def make(hist,b,cars,confidence=False):
    n=len(hist);ss,idx=universe(cars,b);k=len(ss)
    if not n:return {},0
    # Each row is a race, not a winning-label count. Ties can have >1 winning selection.
    C=np.zeros(k);Q=np.zeros((4,k));nn=np.zeros(4)
    half=np.zeros((2,k));nh=np.zeros(2)
    for i,(_,_,labels) in enumerate(hist):
        q=min(3,4*i//n);j=int(i>=n//2);nn[q]+=1;nh[j]+=1
        for s in labels[b]:
            pos=idx[s];C[pos]+=1;Q[q,pos]+=1;half[j,pos]+=1
    assert (C<=n).all() and np.allclose(C,half.sum(axis=0))
    p=C/n;u=p.sum()/k
    sm=lambda a:(C+a*u)/(n+a)
    early,late=half
    p1=(early+5*u)/(nh[0]+5);p2=(late+5*u)/(nh[1]+5)
    geo=np.sqrt(p1*p2);geo*=p.sum()/geo.sum()
    # Marginal probabilities, no normalization of ties to a single winner.
    probs={"raw":p,"uniform5":sm(5),"uniform20":sm(20),"uniform50":sm(50),"uniform100":sm(100),
       "recent_weight2":(early+2*late)/(nh[0]+2*nh[1]),"recent_half":late/nh[1],"stable_geometric":np.minimum(1,geo)}
    if confidence:
        hmin=np.minimum(early/nh[0],late/nh[1]) if nh[0]>0 else np.zeros(k)
        qmin=np.min(Q/nn[:,None],axis=0) if np.all(nn>0) else np.zeros(k)
        if nh[0]>0:
            r1,r2=rank(early/nh[0]),rank(late/nh[1]);consistency=np.minimum(r1,r2)/np.maximum(r1,r2)
        else:consistency=np.zeros(k)
        probs.update(wilson80=wilson(p,n,1.2815515655),wilson90=wilson(p,n,1.644853627),wilson95=wilson(p,n,1.959963985),
          half_min=hmin,quarter_min=qmin,rank_consistency=p*consistency,stable_wilson90=np.minimum(wilson(p,n,1.644853627),hmin))
    return probs,n
def write_csv(p,rr):
    with p.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rr[0]));w.writeheader();w.writerows(rr)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    a=argparse.ArgumentParser();a.add_argument("--source",required=True);a.add_argument("--out",required=True);a=a.parse_args()
    out=Path(a.out);out.mkdir(parents=True,exist_ok=True);hist=defaultdict(list);cards={};yc=Counter()
    for r,c,cars in rows(a.source):
        date=r["race_date"];y=int(date[:4]);yc[y]+=1
        if y==2026:
            cards[r["race_id"]]=(date,c,cars)
            continue
        assert 2015<=y<=2025
        ls={b:tuple(r["winning_selections"][b]) for b in BETS}
        for b,ss in ls.items():assert ss and len(ss)==len(set(ss)) and all(s in universe(cars,b)[1] for s in ss)
        hist[c].append((date,r["race_id"],ls))
    assert sum(yc.values())-yc[2026]==238721 and len(cards)==22928
    for rr in hist.values():rr.sort(key=lambda r:(r[0],r[1]))
    # Annual walk-forward validation, aggregate ALL legal combos per composition.
    V=defaultdict(Counter)
    for y in (2023,2024,2025):
        known=0;unknown=0
        for c,rr in hist.items():
            past=[r for r in rr if int(r[0][:4])<y];val=[r for r in rr if int(r[0][:4])==y]
            if not val:continue
            if not past:unknown+=len(val);continue
            known+=len(val);cars="".join(sorted(c.replace("/","")))
            for b in BETS:
                pp,n=make(past,b,cars);ss,idx=universe(cars,b);t=np.zeros(len(ss))
                for r in val:
                    for s in r[2][b]:t[idx[s]]+=1
                m=len(val)
                for method,p in pp.items():
                    q=np.clip(p,1e-12,1-1e-12)
                    ll=float((-t*np.log(q)-(m-t)*np.log1p(-q)).sum())
                    br=float((t*(1-p)**2+(m-t)*p*p).sum())
                    for g in ("all",band(n)):
                        v=V[b,g,method];v["races"]+=m;v["logloss_sum"]+=ll;v["brier_sum"]+=br
        print("VALIDATION_YEAR",y,"known",known,"unknown",unknown,flush=True)
    vr=[dict(bet=b,support=g,method=m,**v,logloss_per_race=v["logloss_sum"]/v["races"],brier_per_race=v["brier_sum"]/v["races"]) for (b,g,m),v in sorted(V.items())]
    write_csv(out/"validation.csv",vr)
    choices={}
    for b in BETS:
        choices[b]={}
        for g in ("all","1-4","5-9","10-19","20-49","50-99","100-199","200+"):
            choices[b][g]=min(PROBS,key=lambda m:V[b,g,m]["logloss_sum"]/V[b,g,m]["races"]) if V[b,g,"raw"]["races"] else "raw"
    fixed={"probability_choices":choices,"probability_variants":PROBS,"fixed_confidence_scores":SCORES,"threshold":"score * final odds > 1","validation":"2023-2025 annual forward full universe binary logloss; no odds/payout; no 2026 tuning"}
    (out/"frozen_plan.json").write_text(json.dumps(fixed,indent=2));plan_sha=sha(out/"frozen_plan.json")
    print("FROZEN_PLAN",json.dumps(fixed),flush=True)
    # Stage B: 2026 card and odds, before opening official results again.
    op=loadyear(2026);books={};audit=Counter()
    with gzip.open(op,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);audit["odds_rows"]+=1;rid=r["race_id"]
            if rid in cards:
                assert rid not in books;books[rid]=r["odds"]
    assert len(books)==10302
    # Process one exact composition at a time; use cached predictions on all its 2026 races.
    groups=defaultdict(list)
    for rid in books:groups[cards[rid][1]].append(rid)
    selection=out/"frozen_2026_predictions.jsonl.gz"
    with gzip.open(selection,"wt",encoding="utf-8",compresslevel=3) as f:
        for c,rids in sorted(groups.items()):
            cars=cards[rids[0]][2];rr=hist.get(c,[])
            for b,jp in BETS.items():
                ss,idx=universe(cars,b);pp,n=make(rr,b,cars,True)
                if n:
                    pp["validated_global"]=pp[choices[b]["all"]];pp["validated_support"]=pp[choices[b][band(n)]]
                    mat=np.stack([pp[m] for m in METHODS])
                for rid in sorted(rids):
                    date=cards[rid][0];raw=books[rid][jp];book={k.replace("=","-"):v for k,v in raw.items()}
                    assert len(book)==len(raw)==len(ss) and set(book)==set(ss)
                    odds=np.array([book[s] for s in ss]);assert np.isfinite(odds).all() and (odds>=1).all()
                    audit[b+":valid"]+=1;audit[b+":no_history"]+=int(not n)
                    if n:
                        ev=mat*odds
                        sel=ev>1+1e-12
                        # exact integer arithmetic for raw threshold (odds are decimal tenths).
                        cs=np.rint(pp["raw"]*n).astype(np.int64);od10=np.rint(odds*10).astype(np.int64)
                        assert np.max(np.abs(odds*10-od10))<1e-7
                        sel[0]=cs*od10>10*n
                        # Compact bitsets and scores on every legal selection, no result.
                        masks=[np.packbits(s).tobytes().hex() for s in sel]
                        counts=sel.sum(axis=1).tolist();pred=(ev*sel).sum(axis=1).tolist()
                        rawprob=pp["raw"].tolist()
                    else:
                        masks=[];counts=[0]*len(METHODS);pred=[0.0]*len(METHODS);rawprob=[]
                    f.write(json.dumps([rid,date,b,c,n,masks,counts,pred,rawprob],separators=(",",":"))+"\n")
    assert audit["trifecta:valid"]==audit["trio:valid"]==10302
    selection_sha=sha(selection);assert sha(out/"frozen_plan.json")==plan_sha
    print("PREDICTIONS_FROZEN",selection_sha,json.dumps(dict(audit)),flush=True)
    del books
    # Stage C official truth. No selection changes.
    truth={}
    for r,c,cars in rows(a.source):
        if r["race_id"] in cards and r["race_date"].startswith("2026-"):
            truth[r["race_id"]]={b:{s:r["payouts"][b][s] for s in r["winning_selections"][b]} for b in BETS}
    M=defaultdict(Counter);cal=defaultdict(Counter)
    with gzip.open(selection,"rt",encoding="utf-8") as f,gzip.open(out/"settlement.csv.gz","wt",encoding="utf-8",newline="") as g:
        w=csv.writer(g);w.writerow(["race_id","date","bet","composition","past_n","method","tickets","hit_tickets","payout_yen","predicted_score_sum"])
        for l in f:
            rid,date,b,c,n,masks,counts,pred,p=l and json.loads(l)
            cars=cards[rid][2];ss,idx=universe(cars,b);paid=truth[rid][b];assert paid and all(isinstance(v,int) and v>0 for v in paid.values())
            winids=[idx[s] for s in paid];pay=np.array(list(paid.values()),dtype=np.int64)
            group=band(n) if n else "0"
            if n:
                p=np.array(p);actual=np.zeros(len(ss));actual[winids]=1
                for name,mask in (("all",np.ones(len(ss),bool)),("observed",p>0),("unseen",p==0)):
                    t=cal[b,group,name];t["selections"]+=int(mask.sum());t["predicted_hits"]+=float(p[mask].sum());t["actual_hits"]+=int(actual[mask].sum());t["brier_sum"]+=float(((p[mask]-actual[mask])**2).sum())
            for i,m in enumerate(METHODS):
                k=counts[i]
                if n:
                    mask=np.unpackbits(np.frombuffer(bytes.fromhex(masks[i]),dtype=np.uint8))[:len(ss)].astype(bool)
                    assert int(mask.sum())==k
                    hits=int(mask[winids].sum());payout=int(pay[mask[winids]].sum())
                else:hits=payout=0
                for cohort,z in (("all","all"),("support",group),("month",date[:7])):
                    v=M[b,m,cohort,z];v["races"]+=1;v["selected_races"]+=int(k>0);v["tickets"]+=k;v["hits"]+=hits;v["hit_races"]+=int(hits>0);v["payout_yen"]+=payout;v["score_sum"]+=pred[i]
                w.writerow([rid,date,b,c,n,m,k,hits,payout,pred[i]])
    assert sha(selection)==selection_sha and sha(out/"frozen_plan.json")==plan_sha
    for b,t,p in (("trifecta",235072,16145610),("trio",86810,5308500)):
        base=M[b,"raw","all","all"];assert base["tickets"]==t and base["payout_yen"]==p,dict(base)
    rr=[]
    for (b,m,co,z),v in sorted(M.items()):
        t=v["tickets"];r=v["selected_races"]
        rr.append(dict(bet=b,method=m,cohort=co,group=z,**v,roi_pct=v["payout_yen"]/t if t else None,avg_points=t/r if r else None,hit_race_pct=100*v["hit_races"]/r if r else None,score_roi_pct=100*v["score_sum"]/t if t else None,profit_yen=v["payout_yen"]-100*t))
    write_csv(out/"metrics.csv",rr)
    cr=[dict(bet=b,support=g,subset=s,**v,actual_over_predicted=v["actual_hits"]/v["predicted_hits"] if v["predicted_hits"] else None,brier_per_selection=v["brier_sum"]/v["selections"] if v["selections"] else None) for (b,g,s),v in sorted(cal.items())]
    write_csv(out/"full_universe_calibration.csv",cr)
    summary={"source_year_counts":dict(yc),"odds_ref":REF,"odds_sha256":sha(op),"plan_sha256":plan_sha,"selection_sha256":selection_sha,"baseline_reproduced":True,"audit":dict(audit),"choices":choices,"validation_all":[r for r in vr if r["support"]=="all"],"all":[r for r in rr if r["cohort"]=="all"],"support":[r for r in rr if r["cohort"]=="support"],"full_universe_calibration":cr,"note":"2026 already viewed in earlier study, exploratory comparison; no 2026 outcomes used to choose probability methods. Fixed confidence-score variants not chosen using validation ROI. Final odds not live."}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print("VERIFIED_SUMMARY",json.dumps(summary,separators=(",",":")),flush=True)
if __name__=="__main__":main()
