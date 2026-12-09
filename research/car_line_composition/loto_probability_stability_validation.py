#!/usr/bin/env python3
"""Outcome-only historical probability validation. 2026 frozen holdout, final-odds replay.
No rider variables, historical odds/payouts, optimization on 2026, or point cap.
"""
import argparse,csv,gzip,json,math,itertools,hashlib
from pathlib import Path
from collections import Counter,defaultdict
from functools import lru_cache
import numpy as np
from final_odds_audit import loadyear,REF
BETS={"trifecta":"3連単","trio":"3連複"}
MODELS=("raw","uniform","shrink20","shrink100","recent2x","block_arithmetic","block_consensus")
EDGES=(1,5,10,20,50,100,200)
def support(n):return max((v for v in EDGES if v<=n),default=0)
@lru_cache(maxsize=1024)
def universe(cars,b):
    g=itertools.permutations(cars,3) if b=="trifecta" else itertools.combinations(cars,3)
    names=tuple("-".join(t) for t in g)
    return names,{s:i for i,s in enumerate(names)}
def source(p):
    seen=set()
    with gzip.open(p,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);rid=r["race_id"];assert rid not in seen and r["usable_normal"] and not r.get("absence_cars")
            seen.add(rid);c="/".join(sorted(r["composition"].split("/")));cars="".join(sorted(c.replace("/","")));assert len(cars)==len(set(cars))==r["field_size"]
            yield r,c,cars
    assert len(seen)==261649
def sha(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for ch in iter(lambda:f.read(1024*1024),b""):h.update(ch)
    return h.hexdigest()
def arr(c,names):return np.fromiter((c.get(s,0) for s in names),dtype=float,count=len(names))
def probs(hist,y,names):
    # Each block is a non-overlapping 3-calendar-year period ending before evaluation year.
    n=0;h=np.zeros(len(names));rn=0;rh=h.copy();blocks=defaultdict(lambda:[0,Counter()])
    for yr,(ny,hy) in hist.items():
        if yr>=y:continue
        n+=ny;h+=arr(hy,names)
        if yr>=y-3:rn+=ny;rh+=arr(hy,names)
        z=(y-1-yr)//3;blocks[z][0]+=ny;blocks[z][1].update(hy)
    if not n:return 0,{}
    mass=h.sum()/n;u=np.full(len(h),mass/len(h))
    raw=h/n
    a=(h+20*u)/(n+20);aa=(h+100*u)/(n+100)
    recent=(h+rh+20*u)/(n+rn+20)
    # Compare arithmetic and geometric pooling of identically smoothed block vectors.
    # Weights are observed block sizes. No current-year information.
    w=[];bp=[]
    for z,(bn,bh) in sorted(blocks.items()):
        if bn:
            w.append(bn/n);bp.append((arr(bh,names)+10*u)/(bn+10))
    w=np.array(w);bp=np.array(bp)
    ar=np.sum(w[:,None]*bp,axis=0)
    geo=np.exp(np.sum(w[:,None]*np.log(np.clip(bp,1e-15,1)),axis=0))
    geo*=mass/geo.sum()
    # Respect binary marginal bounds even in unusual dead-heat-heavy compositions.
    for v in (ar,geo):
        if v.max()>1:
            for _ in range(len(v)):
                excess=np.maximum(v-1,0).sum();v[:]=np.minimum(v,1)
                if excess<1e-12:break
                avail=1-v;v+=excess*avail/avail.sum()
    result=dict(raw=raw,uniform=u,shrink20=a,shrink100=aa,recent2x=recent,block_arithmetic=ar,block_consensus=geo)
    assert all(np.isfinite(v).all() and (v>=0).all() and (v<=1+1e-12).all() for v in result.values())
    return n,result
def lower(p,n):
    # One-sided 95% Wilson lower bound on empirical binary frequency (not a calibrated point probability).
    z=1.6448536269514722
    return np.maximum(0,(p+z*z/(2*n)-z*np.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n))
def score(store,key,p,m,h):
    v=store[key];q=np.clip(p,1e-12,1-1e-12)
    v["races"]+=m;v["candidates"]+=m*len(p);v["logloss_sum"]+=float(-np.sum(h*np.log(q)+(m-h)*np.log1p(-q)))
    v["brier_sum"]+=float(np.sum(m*p*p-2*h*p+h))
    v["top1_hits"]+=float(h[int(np.argmax(p))]);v["expected_hits"]+=float(p.sum()*m);v["actual_hits"]+=float(h.sum())
def tab(store,keys):
    out=[]
    for k,v in sorted(store.items()):
        row=dict(zip(keys,k));row.update(v)
        if "logloss_sum" in v:
            row.update(logloss_per_race=v["logloss_sum"]/v["races"],brier_per_race=v["brier_sum"]/v["races"],top1_pct=100*v["top1_hits"]/v["races"])
        if "tickets" in v:
            t=v["tickets"];row.update(roi_pct=v["payout_yen"]/t if t else None,mean_estimated_roi_pct=v["expected_yen"]/t if t else None,hit_pct=100*v["hits"]/t if t else None,actual_over_expected_hits=v["hits"]/v["expected_hits"] if v["expected_hits"] else None,stake_yen=t*100)
        out.append(row)
    return out
def save(p,rs):
    keys=list(dict.fromkeys(k for r in rs for k in r))
    with p.open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows(rs)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--out",required=True);a=ap.parse_args();out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    hist=defaultdict(dict);years=Counter();cards={};cars_by={}
    for r,c,cars in source(a.source):
        y=int(r["race_date"][:4]);years[y]+=1
        if y==2026:
            cards[r["race_id"]]=(r["race_date"],c,cars);continue
        assert 2015<=y<=2025
        cars_by[c]=cars
        for b in BETS:
            ss=r["winning_selections"][b];assert ss and len(ss)==len(set(ss)) and all(s in universe(cars,b)[1] for s in ss)
            v=hist[b,c].setdefault(y,[0,Counter()]);v[0]+=1;v[1].update(ss)
    assert len(cards)==22928 and sum(years.values())-len(cards)==238721
    print("HISTORICAL_COUNTS",dict(years),flush=True)
    # All-candidate annual rolling validations, no odds. 2020-2025 held out one year at a time.
    V=defaultdict(Counter);annual=defaultdict(Counter);missing=Counter()
    for (b,c),hy in hist.items():
        names,_=universe(cars_by[c],b)
        for y in range(2020,2026):
            if y not in hy:continue
            m,truth=hy[y];n,ps=probs(hy,y,names)
            if not n:missing[b,y]+=m;continue
            h=arr(truth,names);nb=support(n)
            for model,p in ps.items():
                score(V,(b,nb,model),p,m,h);score(annual,(b,y,nb,model),p,m,h)
    choices={}
    for b in BETS:
        for nb in EDGES:
            eligible=[(V[b,nb,mod]["logloss_sum"]/V[b,nb,mod]["races"],mod) for mod in MODELS if V[b,nb,mod]["races"]]
            choices[b,nb]=min(eligible)[1] if eligible else "shrink100"
    save(out/"validation_support.csv",tab(V,("bet","support","model")))
    save(out/"validation_year.csv",tab(annual,("bet","year","support","model")))
    freeze=out/"model_choices.json";freeze.write_text(json.dumps({f"{b}:{n}":m for (b,n),m in choices.items()},indent=2))
    choicehash=sha(freeze);print("FROZEN_MODEL_CHOICES",freeze.read_text(),flush=True)
    # Frozen 2026 probabilities based on 2015-2025 only, without results.
    pc={}
    for _,c,cars in cards.values():
        for b in BETS:
            if (b,c) not in pc:
                names,_=universe(cars,b);n,ps=probs(hist.get((b,c),{}),2026,names)
                if n:ps["chosen"]=ps[choices[b,support(n)]]
                pc[b,c]=(n,ps)
    op=loadyear(2026);books={};audit=Counter()
    with gzip.open(op,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);audit["archive_rows"]+=1;rid=r["race_id"]
            if rid in cards:
                assert rid not in books
                books[rid]=r["odds"]
    # Freeze all decisions BEFORE accessing 2026 truth. Compact gzip audit ledger.
    selection_file=out/"frozen_selections.jsonl.gz"
    with gzip.open(selection_file,"wt",encoding="utf-8",compresslevel=4) as f:
        for rid,book in sorted(books.items()):
            date,c,cars=cards[rid]
            for b,jp in BETS.items():
                names,_=universe(cars,b);od={s.replace("=","-"):v for s,v in book[jp].items()}
                if len(od)!=len(names) or set(od)!=set(names):audit[b+":invalid_book"]+=1;continue
                o=np.array([od[s] for s in names],float)
                if not np.isfinite(o).all() or (o<1).any():audit[b+":invalid_odds"]+=1;continue
                audit[b+":valid"]+=1;n,ps=pc[b,c]
                if not n:audit[b+":no_history"]+=1
                models={}
                if n:
                    for mod,p in {**ps,"raw_wilson95":lower(ps["raw"],n)}.items():
                        ev=p*o;ix=np.flatnonzero(ev>1)
                        models[mod]=[[int(i),float(p[i]),float(ev[i])] for i in ix]
                f.write(json.dumps({"rid":rid,"bet":b,"n":n,"models":models},separators=(",",":"))+"\n")
    selhash=sha(selection_file);print("FROZEN_2026_SELECTIONS",selhash,dict(audit),flush=True)
    del books
    # 2026 truth accessed only after decisions frozen.
    truth={};G=defaultdict(Counter);cal=defaultdict(Counter)
    for r,c,cars in source(a.source):
        if not r["race_date"].startswith("2026-"):continue
        rid=r["race_id"];truth[rid]={}
        for b in BETS:
            names,idx=universe(cars,b);ss=r["winning_selections"][b];truth[rid][b]={idx[s]:r["payouts"][b][s] for s in ss}
            n,ps=pc[b,c]
            if not n:continue
            h=np.zeros(len(names));h[list(truth[rid][b])]=1
            for mod,p in ps.items():
                for nb in (0,support(n)):score(G,(b,nb,mod),p,1,h)
                # All-candidate calibration: aggregate predicted vs observed in fixed probability bins.
                bins=np.searchsorted([.001,.002,.005,.01,.02,.05,.1,.2,.5],p,side="right")
                cnt=np.bincount(bins,minlength=10);sums=np.bincount(bins,weights=p,minlength=10);actual=np.bincount(bins,weights=h,minlength=10)
                for i in np.flatnonzero(cnt):
                    v=cal[b,support(n),mod,int(i)];v["candidates"]+=int(cnt[i]);v["expected_hits"]+=float(sums[i]);v["actual_hits"]+=float(actual[i])
    assert len(truth)==22928
    R=defaultdict(Counter);races_seen=Counter()
    with gzip.open(selection_file,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);rid=r["rid"];b=r["bet"];n=r["n"];date,c,cars=cards[rid];paid=truth[rid][b];races_seen[b]+=1
            for mod in (*MODELS,"chosen","raw_wilson95"):
                picks=r["models"].get(mod,[]);k=len(picks);hits=sum(i in paid for i,p,e in picks);pay=sum(paid.get(i,0) for i,p,e in picks)
                pe=sum(p for i,p,e in picks);ev=sum(e for i,p,e in picks)*100
                for cohort,z in (("all","all"),("support",str(support(n))),("month",date[:7])):
                    v=R[b,mod,cohort,z];v["races"]+=1;v["selected_races"]+=int(k>0);v["tickets"]+=k;v["hits"]+=hits;v["hit_races"]+=int(hits>0);v["payout_yen"]+=pay;v["expected_hits"]+=pe;v["expected_yen"]+=ev
    assert all(races_seen[b]==10302 for b in BETS)
    for b,t,p in (("trifecta",235072,16145610),("trio",86810,5308500)):
        v=R[b,"raw","all","all"];assert v["tickets"]==t and v["payout_yen"]==p,("baseline mismatch",b,dict(v))
    assert sha(freeze)==choicehash and sha(selection_file)==selhash
    gr=tab(G,("bet","support","model"));rr=tab(R,("bet","model","cohort","group"))
    save(out/"holdout_all_candidate_scores.csv",gr);save(out/"holdout_calibration.csv",tab(cal,("bet","support","model","probability_bin")));save(out/"holdout_final_odds_replay.csv",rr)
    summary={"years":dict(years),"source_sha256":sha(a.source),"odds_sha256":sha(op),"odds_ref":REF,"audit":dict(audit),"baseline_reproduced":True,"validation":"2020-2025 annual expanding outcome-only, model chosen by all-candidate binary logloss per support; no 2026 tuning","missing_validation_history":{f"{b}:{y}":n for (b,y),n in missing.items()},"choices":json.loads(freeze.read_text()),"all_candidate":[r for r in gr if r["support"]==0],"large_support_scores":[r for r in gr if r["support"]>=50],"replay_all":[r for r in rr if r["cohort"]=="all"],"replay_support":[r for r in rr if r["cohort"]=="support"],"frozen_choice_sha256":choicehash,"frozen_selection_sha256":selhash,"note":"No past odds or payout used, 2026 final odds retrospective only, 2026 previously examined so not pristine independent holdout. Wilson bound not a point probability. No new minimum support, no point caps."}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print("VERIFIED_SUMMARY",json.dumps(summary),flush=True)
if __name__=="__main__":main()
