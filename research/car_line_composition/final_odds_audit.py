#!/usr/bin/env python3
"""Historical final-price calibration, not a pre-close executable backtest."""
import csv,gzip,json,math,sys,io
from pathlib import Path
from collections import defaultdict,Counter
from itertools import combinations,permutations
from urllib.request import Request,urlopen
from concurrent.futures import ThreadPoolExecutor
import numpy as np
REF="2ecb3359f0aa369d62d32ab4079085ca7fc81689"
BASE=f"https://raw.githubusercontent.com/yuhevita-wq/keirin-market-analysis-/{REF}/data/odds_only/"
OUT=Path("ev-results");OUT.mkdir(exist_ok=True)
BETS={"trio":"3連複","trifecta":"3連単"}
EDGES=np.array([0,.5,.8,1,1.2,1.5,2,3,np.inf])
ALPHAS=(0,20,50)
MIN_N=(5,20,50)
audit=Counter()
def loadyear(y):
    p=OUT/f"odds_{y}.jsonl.gz"
    if not p.exists():
        with urlopen(Request(BASE+p.name,headers={"User-Agent":"composition-odds-audit"}),timeout=180) as r,p.open("wb") as f:
            while chunk:=r.read(1024*1024):f.write(chunk)
    return p
def labels(cars,b):
    iterator=combinations(cars,3) if b=="trio" else permutations(cars,3)
    return ["-".join(x) for x in iterator]
def support(n):return "5-19" if n<20 else "20-49" if n<50 else "50+"
def add(store,key,ev,prob,hit,payout):
    idx=np.searchsorted(EDGES,ev,side="right")-1
    for m in range(len(EDGES)-1):
        mask=idx==m
        n=int(mask.sum())
        if not n:continue
        a=store[key+(m,)]
        a["selections"]+=n;a["races"]+=1;a["hits"]+=int(hit[mask].sum())
        a["expected_hits"]+=float(prob[mask].sum());a["expected_return"]+=float(ev[mask].sum())
        a["actual_return"]+=float(payout[mask].sum())
def main():
    source=Path(sys.argv[1])
    rows=defaultdict(list)
    with gzip.open(source,"rt",encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["labels"]=json.loads(r["winning_selections_json"]);r["paid"]=json.loads(r["payouts_json"])
            rows[r["race_date"][:7]].append(r)
    print("composition races",sum(map(len,rows.values())),flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:files=list(pool.map(loadyear,range(2021,2027)))
    byyear={p.stem.split("_")[-1].split(".")[0]:p for p in files}
    history=defaultdict(Counter);base=defaultdict(Counter);counts=Counter();base_n=Counter()
    store=defaultdict(Counter);yearstore=defaultdict(Counter); cache={}
    for year in sorted({m[:4] for m in rows}):
        months=sorted(m for m in rows if m.startswith(year))
        ids={r["race_id"] for m in months for r in rows[m]}
        odds={}
        if year in byyear:
            with gzip.open(byyear[year],"rt",encoding="utf-8") as f:
                for line in f:
                    d=json.loads(line)
                    if d["race_id"] in ids:odds[d["race_id"]]=d["odds"]
        audit["matched_races_"+year]=len(odds)
        for month in months:
            for r in rows[month]:
                rid=r["race_id"];key=r["composition"];cars="".join(sorted(key.replace("/","")))
                if rid not in odds:continue
                for b,jp in BETS.items():
                    n=counts[key,b]
                    if b not in r["paid"] or b not in r["labels"] or len(r["labels"][b])!=1:
                        audit["missing_or_tied_"+b]+=1;continue
                    if n<5: audit["insufficient_history_"+b]+=1;continue
                    legal=cache.setdefault((cars,b),labels(cars,b))
                    book=odds[rid].get(jp,{})
                    normalized={s.replace("=","-"):v for s,v in book.items()}
                    if len(normalized)!=len(legal) or set(normalized)!=set(legal):
                        audit["market_mismatch_"+b]+=1;continue
                    o=np.array([normalized[s] for s in legal],dtype=float)
                    if not np.isfinite(o).all() or (o<1).any():audit["invalid_odds_"+b]+=1;continue
                    truth=r["labels"][b][0]
                    if truth not in normalized or truth not in r["paid"][b]:audit["result_mismatch_"+b]+=1;continue
                    actual=r["paid"][b][truth]/100
                    # Payout may differ from quoted final odds because of dead heats or source mismatch.
                    if abs(actual-normalized[truth])>.11:
                        audit["winner_price_disagreement_"+b]+=1;continue
                    hit=np.array([s==truth for s in legal])
                    payout=hit.astype(float)*actual
                    c=np.array([history[key,b][s] for s in legal],float)
                    prior=np.array([base[cars,b][s] for s in legal],float)+1/len(legal)
                    prior/=prior.sum()
                    audit["evaluated_"+b]+=1
                    for alpha in ALPHAS:
                        prob=(c+alpha*prior)/(n+alpha)
                        ev=prob*o
                        k=(b,support(n),alpha)
                        add(store,k,ev,prob,hit,payout)
                        add(yearstore,(year,)+k,ev,prob,hit,payout)
            # Update only after evaluating the entire calendar month. Use single-winner
            # labels to keep the probability distribution normalized.
            for r in rows[month]:
                key=r["composition"];cars="".join(sorted(key.replace("/","")))
                for b in BETS:
                    t=r["labels"].get(b,[])
                    if len(t)!=1:continue
                    history[key,b].update(t);base[cars,b].update(t);counts[key,b]+=1;base_n[cars,b]+=1
        print("finished",year,"matched",len(odds),flush=True)
    def save(file,store,prefix):
        with (OUT/file).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f);w.writerow(prefix+["ev_lower","ev_upper","selections","races","hits","hit_rate","mean_estimated_probability","estimated_return_rate","actual_return_rate"])
            for key,a in sorted(store.items()):
                n=a["selections"];i=key[-1]
                w.writerow([*key[:-1],EDGES[i],EDGES[i+1],n,a["races"],a["hits"],a["hits"]/n,a["expected_hits"]/n,a["expected_return"]/n,a["actual_return"]/n])
    save("ev_calibration.csv",store,["bet","prior_examples","alpha"])
    save("ev_yearly.csv",yearstore,["year","bet","prior_examples","alpha"])
    (OUT/"audit.json").write_text(json.dumps(dict(audit),indent=2))
    print("AUDIT",json.dumps(dict(audit)),flush=True)
    for b in BETS:
        for alpha in ALPHAS:
            for band in ("5-19","20-49","50+"):
                for low,high in ((0,3),(3,8),(3,4),(4,5),(5,6),(6,8)):
                    a=Counter()
                    for i in range(low,high):a.update(store[b,band,alpha,i])
                    n=a["selections"]
                    if n:print("EV",b,alpha,band,str(EDGES[low])+"-"+str(EDGES[high]),n,a["hits"],round(a["expected_return"]/n*100,2),round(a["actual_return"]/n*100,2),flush=True)
    if not audit["evaluated_trio"] or not audit["evaluated_trifecta"]:raise RuntimeError("No verified overlap")
if __name__=="__main__":main()
