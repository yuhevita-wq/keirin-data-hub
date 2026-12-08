#!/usr/bin/env python3
"""Loto Keirin v8: descriptive payout distributions and chronological distribution forecasts.
No candidate-ticket selection, EV or ROI optimization. Prices are outcome labels only.
Race class/stage metadata is joined by race_id; no odds values enter the forecasts.
"""
import csv,gzip,json,sys,math,re
from collections import Counter,defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from final_odds_audit import loadyear,REF
from loto_keirin_v7_race_type import classify,family

EDGES=np.array([0,500,1000,2000,3000,5000,10000,20000,30000,50000,100000,np.inf])
TAILS=(1000,3000,5000,10000,30000,100000)
B=len(EDGES)-1
BET=("trio","trifecta")
def typ(raw):
    s=str(raw or "")
    s=re.sub(r"一予選|一予(?=$|[0-9AB])","一次予選",s)
    s=re.sub(r"二予選|二予(?=$|[0-9AB])","二次予選",s)
    return classify(s)
def shape(comp):return "-".join(map(str,sorted(map(len,comp.split("/")),reverse=True)))
def binid(v):return int(np.searchsorted(EDGES,v,side="right")-1)
def keys(comp,c,s):
    g=sum(map(len,comp.split("/")));sh=shape(comp);f=family(s)
    return {"field":(g,), "shape":(g,sh), "exact":(g,comp),
            "class":(g,c),"stage":(g,c,f),"detail":(g,c,s),
            "shape_class":(g,sh,c),"shape_stage":(g,sh,c,f),"shape_detail":(g,sh,c,s),
            "exact_class":(g,comp,c),"exact_stage":(g,comp,c,f),"exact_detail":(g,comp,c,s)}
PARENT={"shape":"field","exact":"shape","class":"field","stage":"class","detail":"stage",
        "shape_class":"shape","shape_stage":"shape_class","shape_detail":"shape_stage",
        "exact_class":"exact","exact_stage":"exact_class","exact_detail":"exact_stage"}
def prob(h,k,prior,a):
    v=h.get(k)
    return prior.copy() if v is None else (v+a*prior)/(v.sum()+a)
def selftest():
    assert shape("123/45/67")=="3-2-2" and shape("321/45/67")=="3-2-2"
    assert keys("123/45/67","S級","一般")["exact"]!=keys("321/45/67","S級","一般")["exact"]
    assert typ("G3/S級二予選")==("S級","二次予選")
    assert binid(10000)==6
    p=prob({},("x",),np.ones(B)/B,20);assert abs(p.sum()-1)<1e-10
def main():
    selftest();source=sys.argv[1];out=Path("payout-results");out.mkdir(exist_ok=True)
    rows=defaultdict(list);audit=Counter();rawcounts=Counter()
    with gzip.open(source,"rt",encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):rows[r["race_date"][:4]].append(r)
    with ThreadPoolExecutor(max_workers=6) as pool:files=list(pool.map(loadyear,range(2021,2027)))
    byyear={p.name.split("_")[1].split(".")[0]:p for p in files}
    d=defaultdict(list);train={b:defaultdict(lambda:np.zeros(B)) for b in BET}
    monthrows=defaultdict(list)
    for year in sorted(rows):
        ids={r["race_id"] for r in rows[year]};meta={};conflicts=set()
        with gzip.open(byyear[year],"rt",encoding="utf-8") as f:
            for line in f:
                r=json.loads(line);rid=r["race_id"]
                if rid not in ids:continue
                raw=str(r.get("race_type",""))
                if rid in meta and meta[rid]!=raw:conflicts.add(rid)
                meta[rid]=raw
        for r in rows[year]:
            rid=r["race_id"];comp=r["composition"];month=r["race_date"][:7]
            raw=meta.get(rid,"") if rid not in conflicts else ""
            c,s=typ(raw);rawcounts[year,raw,c,s]+=1
            ok=c!="不明" and s!="不明"
            audit["source_races"]+=1;audit["known_class_stage"]+=int(ok);audit["metadata_conflicts"]+=int(rid in conflicts)
            paid=json.loads(r["payouts_json"])
            K=keys(comp,c,s)
            for b in BET:
                v=paid.get(b,{})
                if len(v)!=1:audit[b+"_missing_or_multiple"]+=1;continue
                pay=int(next(iter(v.values())))
                if pay<=0:audit[b+"_invalid"]+=1;continue
                audit[b+"_valid"]+=1
                for level in ("field","shape","exact"):
                    for period in ("all",year):
                        d["all_payouts",b,period,level,K[level]].append(pay)
                if not ok:continue
                audit[b+"_matched"]+=1
                for level,key in K.items():
                    for period in ("all",year):
                        d["matched",b,period,level,key].append(pay)
                monthrows[month].append((b,K,pay))
        print("YEAR",year,"source",len(rows[year]),"metadata",len(meta),"conflicts",len(conflicts),flush=True)
    def save(name,header,iterable):
        with (out/name).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f);w.writerow(header);w.writerows(iterable)
    def stats():
        for (cohort,b,period,level,key),v in sorted(d.items(),key=lambda x:str(x[0])):
            a=np.asarray(v);n=len(a)
            q=np.quantile(a,[.1,.25,.5,.75,.9,.95,.99])
            hist=np.bincount(np.searchsorted(EDGES,a,side="right")-1,minlength=B)
            yield (cohort,b,period,level,json.dumps(key,ensure_ascii=False),n,float(a.mean()),*q,*(float(np.mean(a>=t)) for t in TAILS),*hist)
    save("distribution.csv",["cohort","bet","period","level","key","races","mean_yen","p10","p25","median","p75","p90","p95","p99"]+["rate_ge_"+str(t) for t in TAILS]+["bin_"+str(i) for i in range(B)],stats())
    # Fixed identical monthly test races. All levels include unseen-key fallback.
    # Models forecast payout-bin probabilities, not winning combinations.
    scores=defaultdict(lambda:np.zeros(5));cal=defaultdict(lambda:np.zeros((len(TAILS),4)))
    support=defaultdict(Counter)
    for month in sorted(monthrows):
        for b,K,pay in monthrows[month]:
            H=train[b];j=binid(pay);one=np.eye(B)[j]
            root=H.get(("field",K["field"]))
            if root is None or root.sum()<100:continue
            for a in (10,50,200):
                P={"field":prob(H,("field",K["field"]),np.ones(B)/B,a)}
                for n,parent in PARENT.items():P[n]=prob(H,(n,K[n]),P[parent],a)
                for n,p in P.items():
                    name=n+"_"+str(a);r=scores[month,b,name]
                    loss=-math.log(max(1e-15,p[j]));base=-math.log(max(1e-15,P["field"][j]))
                    r+=np.array([1,loss,float(np.sum((p-one)**2)),loss-base,(loss-base)**2])
                    for i,t in enumerate(TAILS):
                        pred=float(p[np.searchsorted(EDGES,t,side="left"):].sum())
                        actual=int(pay>=t)
                        cal[month,b,name][i]+=np.array([1,actual,pred,(pred-actual)**2])
                    if a==50:
                        h=H.get((n,K[n]));count=0 if h is None else int(h.sum())
                        support[month,b,n]["0" if count==0 else "1-9" if count<10 else "10-49" if count<50 else "50+ "]+=1
        for b,K,pay in monthrows[month]:
            j=binid(pay)
            for n,key in K.items():train[b][n,key][j]+=1
    agg=defaultdict(lambda:np.zeros(5));ca=defaultdict(lambda:np.zeros((len(TAILS),4)))
    for (m,b,n),v in scores.items():
        for period in ("all",m[:4]):agg[period,b,n]+=v
    for (m,b,n),v in cal.items():
        for period in ("all",m[:4]):ca[period,b,n]+=v
    def score(k,v):
        N=v[0];return (*k,int(N),v[1]/N,v[2]/N,v[3]/N)
    save("forecast_scores.csv",["period","bet","model","races","logloss","brier","delta_vs_field"],(score(k,v) for k,v in sorted({**scores,**agg}.items())))
    save("tail_calibration.csv",["period","bet","model","threshold_yen","races","actual_count","expected_count","brier"],((*k,t,int(v[i,0]),int(v[i,1]),v[i,2],v[i,3]/v[i,0]) for k,v in sorted({**cal,**ca}.items()) for i,t in enumerate(TAILS)))
    save("support.csv",["month","bet","level","prior_races","count"],((*k,band,n) for k,v in sorted(support.items()) for band,n in sorted(v.items())))
    save("race_type_audit.csv",["year","raw","class","stage","races"],((*k,v) for k,v in sorted(rawcounts.items())))
    for b in BET:
        for period in ("all","2025","2026"):
            candidates=[score(k,v) for k,v in agg.items() if k[:2]==(period,b)]
            for row in sorted(candidates,key=lambda r:r[4])[:5]:print("BEST",*row,flush=True)
            for k,v in agg.items():
                if k[:2]==(period,b) and k[2] in ("field_50","shape_50","exact_50","class_50","stage_50","shape_stage_50","exact_stage_50"):print("COMPARE",*score(k,v),flush=True)
    (out/"audit.json").write_text(json.dumps({"source":REF,"audit":dict(audit),"bins_yen":[str(v) for v in EDGES],"notes":"single settled payout; exact composition preserved; line-size abstraction is separate; label join restricts matched cohort; 2026 only available archive period; monthly past-only forecasts; no wagering decisions"},ensure_ascii=False,indent=2))
    print("AUDIT",json.dumps(dict(audit)),flush=True)
    if not scores:raise RuntimeError("no paired forecasts")
if __name__=="__main__":
    if sys.argv[1:]==["--selftest"]:selftest();print("SELFTEST_OK")
    else:main()
