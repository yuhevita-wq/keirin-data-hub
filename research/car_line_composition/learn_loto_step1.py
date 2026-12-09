#!/usr/bin/env python3
"""Step 1: learn marginal occurrence probabilities, without odds or payout amounts.
Only ordinary exact car-number/ordered-line patterns. Strict monthly prequential evaluation.
Independent binary labels per legal selection, including multiple winners from dead heats.
"""
import argparse,csv,gzip,json,itertools,math
from collections import Counter,defaultdict
from pathlib import Path
from functools import lru_cache
import numpy as np

BETS=("trifecta","trio","exacta","quinella","wide","frame_exacta","frame_quinella")
STRENGTHS=(0.5,2,5,10,20,50,100,200)
MODELS=("uniform","car_only","exact_empirical")+tuple(f"{p}_{a:g}" for p in ("exact_uniform","exact_car") for a in STRENGTHS)
LEARNABLE=MODELS[2:] # exact-line family; retain two independent no-line controls
FRAME={1:1,2:2,3:3,4:4,5:4,6:5,7:5,8:6,9:6}

@lru_cache(None)
def universe(cars,bet):
    n=len(cars)
    if bet.startswith("frame_"):
        if cars!="123456789":raise ValueError("frame mapping not verified for non-nine-car field")
        seq={tuple(FRAME[int(x)] for x in p) for p in itertools.permutations(cars,2)}
        if bet=="frame_quinella":seq={tuple(sorted(p)) for p in seq}
        keys=tuple("-".join(map(str,p)) for p in sorted(seq))
    else:
        k=3 if bet in ("trifecta","trio") else 2
        gen=itertools.permutations if bet in ("trifecta","exacta") else itertools.combinations
        keys=tuple("-".join(p) for p in gen(cars,k))
    return keys,{k:i for i,k in enumerate(keys)}

def canonical(comp):
    gs=comp.split("/")
    cars="".join(gs)
    if not gs or any(not g or any(x not in "123456789" for x in g) for g in gs) or len(set(cars))!=len(cars):raise ValueError("invalid line")
    return "/".join(sorted(gs)),"".join(sorted(cars))

def probs(e,ne,g,ng,bet):
    K=len(e)
    expected=ng and g.sum()/ng or (3 if bet=="wide" else 1)
    u=np.full(K,expected/K,dtype=np.float64)
    base=(g+20*u)/(ng+20)
    d={"uniform":u,"car_only":base,"exact_empirical":e/ne if ne else u}
    for a in STRENGTHS:
        d[f"exact_uniform_{a:g}"]=(e+a*u)/(ne+a)
        d[f"exact_car_{a:g}"]=(e+a*base)/(ne+a)
    return d

def empty(k):return [0,np.zeros(k,dtype=np.int32)]
def scores(p,h,n):
    p=np.clip(p,1e-9,1-1e-9)
    ll=-np.sum(h*np.log(p)+(n-h)*np.log1p(-p))
    br=n*np.dot(p,p)-2*np.dot(h,p)+h.sum()
    return np.array([n,ll,br,h[int(np.argmax(p))],n*p.sum(),h.sum(),n*len(p)],dtype=np.float64)

def support(n):return "0" if n==0 else "1-4" if n<5 else "5-19" if n<20 else "20-49" if n<50 else "50+"
def selftest():
    k,c=canonical("73/146/52");assert (k,c)==("146/52/73","1234567")
    assert canonical("641/52/73")[0]!=k
    assert len(universe(c,"trifecta")[0])==210
    assert len(universe(c,"trio")[0])==35
    assert len(universe("123456789","frame_exacta")[0])==33
    assert len(universe("123456789","frame_quinella")[0])==18
    e=np.array([2,2,0]);g=np.array([2,2,0])
    assert np.allclose(probs(e,2,g,2,"trifecta")["exact_empirical"],[1,1,0])
    # Two races, one has two winners; sum of marginal probabilities is NOT forced to one.
    p=np.array([.5,.5,.5]);h=np.array([1,1,1]);assert abs(scores(p,h,2)[1]-6*math.log(2))<1e-10
    print("SELFTEST_OK",flush=True)

def write_stats(path,metrics,cols):
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(cols+["races","logloss_sum_per_race","brier_sum_per_race","top1_hit_rate","mean_predicted_winners","mean_actual_winners","candidate_observations"])
        for k,v in sorted(metrics.items()):
            n=v[0]
            if n:w.writerow(list(k)+[int(n),v[1]/n,v[2]/n,v[3]/n,v[4]/n,v[5]/n,int(v[6])])

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--bet",choices=BETS,required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    selftest();bet=a.bet;out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    months=defaultdict(dict);seen=set();counts=Counter();tie=0
    with gzip.open(a.source,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);rid=r["race_id"]
            assert rid not in seen and r["usable_normal"] and not r.get("absence_cars") and not r.get("competition_composition")
            seen.add(rid);counts["source_normal"]+=1
            sels=r["winning_selections"].get(bet)
            if not sels:counts["no_verified_bet_label"]+=1;continue
            comp,cars=canonical(r["composition"])
            assert len(cars)==r["field_size"]
            if bet.startswith("frame_") and cars!="123456789":counts["frame_non9_excluded"]+=1;continue
            keys,idx=universe(cars,bet)
            assert len(sels)==len(set(sels)) and all(s in idx for s in sels),(rid,bet,sels)
            k=r["race_date"][:7]
            d=months[k]
            if comp not in d:d[comp]=empty(len(keys))
            rec=d[comp];rec[0]+=1
            for s in sels:rec[1][idx[s]]+=1
            counts["labelled"]+=1;counts["winning_labels"]+=len(sels)
            tie+=int(r["dead_heat_top3"])
    assert counts["source_normal"]==261649 and counts["labelled"]>0
    if bet in ("trifecta","trio"):assert counts["labelled"]==261649
    eh={};gh={};metrics=defaultdict(lambda:np.zeros(7));bandmetrics=defaultdict(lambda:np.zeros(7));mm=defaultdict(lambda:np.zeros(7))
    # Model choice uses only completed prior months. Freeze choices for the entire 2026 evaluation.
    previous=defaultdict(lambda:np.zeros(2));frozen={};trace=[];prev_month=None
    for month,batch in sorted(months.items()):
        y=int(month[:4]);fields=sorted({len(c.replace("/","")) for c in batch})
        choice={}
        for field in fields:
            opts=[(previous[field,m][1]/previous[field,m][0],m) for m in LEARNABLE if previous[field,m][0]>0]
            choice[field]=min(opts)[1] if opts else "exact_uniform_20"
            if y>=2026 and field not in frozen:
                frozen[field]=choice[field]
            trace.append({"month":month,"field_size":field,"chosen_from_prior":choice[field],"frozen_2026":frozen.get(field),"prior_scored_races":int(previous[field,choice[field]][0])})
        current=defaultdict(lambda:np.zeros(7))
        for comp,(n,h) in batch.items():
            _,cars=canonical(comp);field=len(cars);K=len(h)
            ne,e=eh.get(comp,empty(K));ng,g=gh.get(cars,empty(K))
            assert ne<=ng and np.all(h<=n) and np.all(e<=ne) and np.all(g<=ng)
            pred=probs(e,ne,g,ng,bet)
            vals={m:scores(p,h,n) for m,p in pred.items()}
            vals["adaptive_exact"]=vals[choice[field]]
            if y>=2026:vals["frozen_2026_exact"]=vals[frozen[field]]
            for m,v in vals.items():
                metrics[y,field,m]+=v
                metrics[y,0,m]+=v
                bandmetrics[y,field,support(ne),m]+=v
                current[field,m]+=v
                mm[month,field,m]+=v
        # No outcomes from this month enter either the probabilities or hyperparameter selection above.
        for (field,m),v in current.items():
            if m in LEARNABLE:previous[field,m]+=v[:2]
        for comp,(n,h) in batch.items():
            _,cars=canonical(comp)
            for hist,k in ((eh,comp),(gh,cars)):
                if k not in hist:hist[k]=empty(len(h))
                hist[k][0]+=n;hist[k][1]+=h
        prev_month=month
        print("MONTH",bet,month,sum(v[0] for v in batch.values()),"compositions",len(batch),flush=True)
    assert sum(v[0] for v in eh.values())==counts["labelled"]
    assert sum(v[0] for v in gh.values())==counts["labelled"]
    assert sum(int(v[1].sum()) for v in eh.values())==counts["winning_labels"]
    assert sum(metrics[y,0,"adaptive_exact"][0] for y in range(2015,2027))==counts["labelled"]
    write_stats(out/"yearly_metrics.csv",metrics,["year","field_size","model"])
    write_stats(out/"support_metrics.csv",bandmetrics,["year","field_size","past_exact_support","model"])
    write_stats(out/"monthly_metrics.csv",mm,["month","field_size","model"])
    with (out/"model_choices.json").open("w",encoding="utf-8") as f:json.dump(trace,f,ensure_ascii=False,indent=2)
    final={}
    for field in sorted({len(c) for c in gh}):
        opts=[(previous[field,m][1]/previous[field,m][0],m) for m in LEARNABLE if previous[field,m][0]>0]
        final[field]=min(opts)[1]
    # Compact sufficient statistics: reconstruct every legal selection probability, including zero-hit selections.
    with gzip.open(out/"learned_counts.jsonl.gz","wt",encoding="utf-8") as f:
        for typ,hist in (("exact",eh),("car_only",gh)):
            for k,(n,h) in sorted(hist.items()):
                cars=k if typ=="car_only" else canonical(k)[1];keys,_=universe(cars,bet)
                f.write(json.dumps({"kind":typ,"key":k,"n":n,"hits":{s:int(v) for s,v in zip(keys,h) if v}},separators=(",",":"))+"\n")
    def pack(v):
        return {"races":int(v[0]),"logloss":float(v[1]/v[0]),"brier":float(v[2]/v[0]),"top1_hit_rate":float(v[3]/v[0]),"predicted_winners":float(v[4]/v[0]),"actual_winners":float(v[5]/v[0])}
    summary={"bet":bet,"counts":dict(counts),"dead_heat_races":tie,"last_month":prev_month,"exact_compositions":len(eh),"frozen_2026_choices":frozen,"final_choices_for_future":final,"2026":{m:pack(v) for (y,field,m),v in metrics.items() if y==2026 and field==0},"2026_by_field":{str(field):{m:pack(v) for (y,f,m),v in metrics.items() if y==2026 and f==field} for field in frozen},"definition":"marginal probability of each selection being an official winner; sums may exceed one in ties or wide; logloss is summed across legal selections per race","no_odds_or_payout_amounts_used":True,"no_rider_attributes":True,"contest_excluded":True,"selection_history":"previous months only; 2026 exact choice frozen at first evaluated month by field","frame_policy":"only verified labels on full 9-car fields; frame mapping 1/2/3/45/67/89"}
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print("SUMMARY",json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=="__main__":main()
