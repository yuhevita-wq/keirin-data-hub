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

OUT=Path("loto-threshold-results");OUT.mkdir(exist_ok=True)
BINS={
 "coarse":np.array([1,5,10,20,30,50,100,200,500,1000,np.inf]),
 "fine":np.array([1,2,3,5,7,10,15,20,30,50,75,100,150,200,300,500,750,1000,2000,5000,np.inf])
}
MODELS=("market","frequency","coarse_raw","coarse_s5","coarse_s20","fine_raw","fine_s5","fine_s20")
THRESHOLDS=np.array([1,1.1,1.2,1.3,1.4,1.5,1.6,1.7,1.8,1.9,2,2.25,2.5,2.75,3,3.5,4,4.5,5,6,7,8,9,10,12,15,20,25,30,40,50,75,100],dtype=float)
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
    scan=defaultdict(lambda:np.zeros((len(THRESHOLDS),6),dtype=float))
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
                        sorted_ev=np.sort(ev)
                        counts=L-np.searchsorted(sorted_ev,THRESHOLDS,side="right")
                        hit=ev[win]>THRESHOLDS
                        a=scan[month,b,name]
                        a[:,0]+=1
                        a[:,1]+=counts>0
                        a[:,2]+=counts
                        a[:,3]+=hit
                        a[:,4]+=hit*pay
                        a[:,5]+=np.where(counts>0,np.maximum(0,counts),0)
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
    def summarize(a):
        return (int(a[0]),int(a[1]),int(a[0]-a[1]),int(a[2]),int(a[3]),float(a[4]),float(a[4]/a[2]) if a[2] else "",float(a[3]/a[1]) if a[1] else "")
    header=["period","bet","model","threshold","evaluated_races","selected_races","skipped_races","tickets","hits","return_units","roi","hit_rate"]
    annual=defaultdict(lambda:np.zeros((len(THRESHOLDS),6)))
    pooled=defaultdict(lambda:np.zeros((len(THRESHOLDS),6)))
    for (month,b,name),a in scan.items():
        annual[month[:4],b,name]+=a
        pooled["all",b,name]+=a
        pooled["development" if month<"2026-01" else "2026-check",b,name]+=a
    def records(store):
        for k,a in sorted(store.items()):
            for i,t in enumerate(THRESHOLDS):
                yield (*k,float(t),*summarize(a[i]))
    save("monthly.csv",header,records(scan))
    save("annual.csv",header,records(annual))
    save("threshold_scan.csv",header,records(pooled))
    # 2026 is kept out of threshold selection. Prior model research already inspected 2026,
    # therefore it is a temporal check, not a pristine final test of the entire research.
    # Each annual cohort separately required >=100 hypothetical selections.
    decisions=[]
    for b in BETS:
        for name in MODELS:
            dev=pooled["development",b,name];test=pooled["2026-check",b,name]
            valid=[]
            for i,t in enumerate(THRESHOLDS):
                years=[annual[y,b,name][i] for y in ("2023","2024","2025")]
                if dev[i,2]<1000 or any(a[2]<100 for a in years):continue
                ratios=[a[4]/a[2] for a in years]
                if min(ratios)>1 and dev[i,4]/dev[i,2]>1:
                    valid.append((i,min(ratios),dev[i,4]/dev[i,2]))
            if valid:
                i,_,_=max(valid,key=lambda x:(x[1],x[2],-x[0]))
                decisions.append([b,name,float(THRESHOLDS[i]),*summarize(dev[i]),*summarize(test[i])])
            for period,a in (("all",pooled["all",b,name]),("development",dev),("2026-check",test)):
                eligible=np.flatnonzero(a[:,2]>=1000)
                if len(eligible):
                    i=max(eligible,key=lambda j:a[j,4]/a[j,2])
                    print("SCAN_BEST",period,b,name,float(THRESHOLDS[i]),*summarize(a[i]),flush=True)
                for i in np.flatnonzero((a[:,2]>=1000)&(a[:,4]>a[:,2])):
                    print("SCAN_ABOVE100",period,b,name,float(THRESHOLDS[i]),*summarize(a[i]),flush=True)
    fields=header[4:]
    save("development_selected.csv",["bet","model","threshold"]+["development_"+x for x in fields]+["check_"+x for x in fields],decisions)
    print("DEVELOPMENT_SELECTED",json.dumps(decisions),flush=True)
    print("AUDIT",json.dumps(dict(audit)),flush=True)
    (OUT/"audit.json").write_text(json.dumps({"source_commit":REF,"audit":dict(audit),"thresholds":THRESHOLDS.tolist(),"rule":"all candidate EV strictly greater than threshold; no point restrictions","development_selection":"2023-2025 each >=100 selections and ROI>1, development >=1000 selections; 2026 only temporal check","limitations":"final odds only; threshold grid exploratory; 2026 previously inspected in model research"},indent=2))
    if not scan:raise RuntimeError("No evaluated markets")
if __name__=="__main__":main()
