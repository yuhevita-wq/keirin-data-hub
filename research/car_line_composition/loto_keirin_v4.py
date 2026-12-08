#!/usr/bin/env python3
"""Loto Keirin v4: exact composition x selection x odds band, monthly walk-forward.
Final prices only; no rider, grade, track or race-type features.
"""
import csv,gzip,json,sys,math
from collections import Counter,defaultdict
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from final_odds_audit import loadyear,labels,BETS,REF

OUT=Path("loto-results");OUT.mkdir(exist_ok=True)
BINS={
 "coarse":np.array([1,5,10,20,30,50,100,200,500,1000,np.inf]),
 "fine":np.array([1,2,3,5,7,10,15,20,30,50,75,100,150,200,300,500,750,1000,2000,5000,np.inf])
}
MODELS=("market","frequency","coarse_raw","coarse_s5","coarse_s20","fine_raw","fine_s5","fine_s20")
audit=Counter()
def band(n):return "0-4" if n<5 else "5-19" if n<20 else "20-49" if n<50 else "50+"
def add(m,n,h,pay,expected):
    m["races"]+=1;m["tickets"]+=int(n);m["hit_races"]+=int(h);m["return_units"]+=float(pay);m["expected_units"]+=float(expected)
def save(path,head,rows):
    with (OUT/path).open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f);w.writerow(head);w.writerows(rows)
def main():
    rows=defaultdict(list)
    with gzip.open(sys.argv[1],"rt",encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["labels"]=json.loads(r["winning_selections_json"])
            r["paid"]=json.loads(r["payouts_json"])
            rows[r["race_date"][:7]].append(r)
    with ThreadPoolExecutor(max_workers=6) as pool: files=list(pool.map(loadyear,range(2021,2027)))
    byyear={p.name.split("_")[1].split(".")[0]:p for p in files}
    legal_cache={}; book_cache={}
    # Exact composition and bet: exposure and win counts by legal selection and odds bin.
    cells={name:{} for name in BINS}
    global_cells={name:defaultdict(lambda:None) for name in BINS}
    histories={}; totals=Counter()
    metrics=defaultdict(Counter);scores=defaultdict(Counter);cal=defaultdict(Counter)
    cell_support=defaultdict(Counter)
    point_counts=Counter()
    def getcells(name,key,L):
        d=cells[name]
        if key not in d:
            shape=(L,len(BINS[name])-1)
            d[key]=(np.zeros(shape,dtype=np.uint32),np.zeros(shape,dtype=np.uint32))
        return d[key]
    def getglobal(name,key):
        d=global_cells[name]
        if d[key] is None:
            d[key]=(np.zeros(len(BINS[name])-1,dtype=np.int64),np.zeros(len(BINS[name])-1,dtype=np.int64))
        return d[key]
    for year in sorted({m[:4] for m in rows}):
        months=sorted(m for m in rows if m.startswith(year))
        ids={r["race_id"] for m in months for r in rows[m]}
        books={}
        with gzip.open(byyear[year],"rt",encoding="utf-8") as f:
            for line in f:
                d=json.loads(line)
                if d["race_id"] in ids:books[d["race_id"]]=d["odds"]
        audit["matched_"+year]=len(books)
        for month in months:
            pending=[]
            for r in rows[month]:
                rid=r["race_id"];key=r["composition"];cars="".join(sorted(key.replace("/","")))
                if rid not in books:continue
                for b,jp in BETS.items():
                    truth=r["labels"].get(b,[])
                    if len(truth)!=1 or b not in r["paid"] or truth[0] not in r["paid"][b]:
                        audit["missing_or_tied_"+b]+=1;continue
                    ck=(cars,b)
                    if ck not in legal_cache:
                        legal_cache[ck]=labels(cars,b)
                        book_cache[ck]={s:i for i,s in enumerate(legal_cache[ck])}
                    legal=legal_cache[ck];L=len(legal);idx=np.arange(L)
                    lookup=book_cache[ck];book={s.replace("=","-"):v for s,v in books[rid].get(jp,{}).items()}
                    if len(book)!=L or set(book)!=set(legal) or truth[0] not in lookup:
                        audit["market_mismatch_"+b]+=1;continue
                    o=np.array([book[s] for s in legal],dtype=float)
                    if not np.isfinite(o).all() or (o<1).any():
                        audit["invalid_price_"+b]+=1;continue
                    win=lookup[truth[0]];pay=r["paid"][b][truth[0]]/100
                    if abs(pay-o[win])>.11:
                        audit["winner_price_mismatch_"+b]+=1;continue
                    q=1/o;q/=q.sum()
                    k=(key,b);g=(len(cars),b)
                    bins={name:np.searchsorted(edges,o,side="right")-1 for name,edges in BINS.items()}
                    pending.append((k,g,L,win,bins))
                    n=totals[k];audit["eligible_"+b]+=1
                    if n<5:
                        audit["warmup_"+b]+=1;continue
                    hist=histories[k]
                    probs={"market":q,"frequency":(hist+1/L)/(n+1)}
                    for name,bi in bins.items():
                        e,h=getcells(name,k,L);en=e[idx,bi].astype(float);hn=h[idx,bi].astype(float)
                        ge,gh=getglobal(name,g)
                        # Market prior is adjusted by historical global hit frequency at the same odds band.
                        # Within-band odds variation retained through q; exact cell then shrunk to this prior.
                        gp=(gh[bi]+20*q)/(ge[bi]+20)
                        for a in (0,5,20):
                            if a==0:
                                raw=np.divide(hn,en,out=gp.copy(),where=en>0)
                            else:raw=(hn+a*gp)/(en+a)
                            raw=np.maximum(raw,1e-12);raw/=raw.sum()
                            probs[name+("_raw" if a==0 else "_s"+str(a))]=raw
                        for lower,upper in ((0,1),(1,5),(5,20),(20,np.inf)):
                            mask=(en>=lower)&(en<upper)
                            s=cell_support[year,b,name,str(lower)+"-"+str(upper)]
                            s["candidates"]+=int(mask.sum());s["hits"]+=int(mask[win])
                    for name,p in probs.items():
                        ev=p*o
                        # Identical held-out races for every model, grouped by prior exact history.
                        sk=(year,b,band(n),name)
                        score=scores[sk];score["races"]+=1
                        score["logloss"]-=math.log(max(float(p[win]),1e-12))
                        score["brier"]+=float(np.dot(p,p)-2*p[win]+1)
                        # No fixed or capped number of selections.
                        pick=np.flatnonzero(ev>1.0)
                        point_counts[sk+(len(pick),)]+=1
                        m=metrics[sk+("ev_gt_1.0",)]
                        m["evaluated_races"]+=1
                        if len(pick):
                            h=bool(np.any(pick==win))
                            add(m,len(pick),h,pay if h else 0,float(ev[pick].sum()))
                        # Probability and final-price calibration: weighted by candidate count, not race count.
                        if name in ("market","coarse_s5","fine_s5"):
                            for j in range(len(BINS["coarse"])-1):
                                mask=bins["coarse"]==j
                                count=int(mask.sum())
                                if count:
                                    c=cal[year,b,name,j];c["n"]+=count;c["hits"]+=int(mask[win]);c["pred"]+=float(p[mask].sum())
            # Update only after the entire month, including the warmup observations.
            for k,g,L,win,bins in pending:
                if k not in histories:histories[k]=np.zeros(L,dtype=np.uint32)
                histories[k][win]+=1;totals[k]+=1
                idx=np.arange(L)
                for name,bi in bins.items():
                    e,h=getcells(name,k,L);e[idx,bi]+=1;h[win,bi[win]]+=1
                    ge,gh=getglobal(name,g);ge+=np.bincount(bi,minlength=len(ge));gh[bi[win]]+=1
            print("MONTH",month,"valid markets",len(pending),flush=True)
        print("YEAR",year,"matched",len(books),flush=True)
    def metricrow(k,m):
        return (*k,m["evaluated_races"],m["races"],m["evaluated_races"]-m["races"],m["tickets"],m["hit_races"],m["hit_races"]/m["races"] if m["races"] else "",m["return_units"]/m["tickets"] if m["tickets"] else "",m["expected_units"]/m["tickets"] if m["tickets"] else "")
    save("yearly.csv",["year","bet","prior_examples","model","rule","evaluated_races","races_with_selections","races_without_selections","tickets","hit_races","hit_rate","return_rate","estimated_return_rate"],(metricrow(k,m) for k,m in sorted(metrics.items())))
    pooled=defaultdict(Counter);ps=defaultdict(Counter)
    for (y,b,band_,name,rule),m in metrics.items():pooled[("all",b,band_,name,rule)].update(m);pooled[("all",b,"all",name,rule)].update(m)
    for (y,b,band_,name),m in scores.items():ps["all",b,band_,name].update(m);ps["all",b,"all",name].update(m)
    save("summary.csv",["period","bet","prior_examples","model","rule","evaluated_races","races_with_selections","races_without_selections","tickets","hit_races","hit_rate","return_rate","estimated_return_rate"],(metricrow(k,m) for k,m in sorted(pooled.items())))
    save("probability_scores.csv",["period","bet","prior_examples","model","races","logloss","brier"],((*k,m["races"],m["logloss"]/m["races"],m["brier"]/m["races"]) for k,m in sorted({**scores,**ps}.items())))
    save("odds_calibration.csv",["year","bet","model","odds_low","odds_high","candidates","hits","observed_rate","estimated_rate"],((y,b,name,BINS["coarse"][j],BINS["coarse"][j+1],m["n"],m["hits"],m["hits"]/m["n"],m["pred"]/m["n"]) for (y,b,name,j),m in sorted(cal.items())))
    save("point_count_distribution.csv",["year","bet","prior_examples","model","observed_point_count","races"],((*k,v) for k,v in sorted(point_counts.items())))
    save("cell_support.csv",["year","bet","binning","prior_cell_count","candidates","hits"],((*k,m["candidates"],m["hits"]) for k,m in sorted(cell_support.items())))
    (OUT/"audit.json").write_text(json.dumps({"source_commit":REF,"audit":dict(audit),"bins":{k:v[:-1].tolist()+["inf"] for k,v in BINS.items()},"models":MODELS,"selection_rule":"all selections with p * final_odds > 1.0; no point limits"},indent=2))
    print("AUDIT",json.dumps(dict(audit)),flush=True)
    for k,m in sorted(ps.items()):
        if k[2]=="all":print("SCORE",*k,m["races"],round(m["logloss"]/m["races"],5),round(m["brier"]/m["races"],6),flush=True)
    for k,m in sorted(pooled.items()):
        if k[2]=="all":
            print("RESULT",*k,"evaluated",m["evaluated_races"],"selected_races",m["races"],"tickets",m["tickets"],"hit_pct",round(m["hit_races"]/m["races"]*100,2) if m["races"] else None,"roi_pct",round(m["return_units"]/m["tickets"]*100,2) if m["tickets"] else None,"estimated_pct",round(m["expected_units"]/m["tickets"]*100,2) if m["tickets"] else None,flush=True)
    if not scores:raise RuntimeError("No evaluable markets")
if __name__=="__main__":main()
