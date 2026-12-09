#!/usr/bin/env python3
"""Loto exact-history incremental information audit, NOT a betting rule.
2015-25 outcome-only counts. 2026 complete final odds. Before results are
consulted, form market-rank strata, then compare historical frequency rank
inside each market stratum. No historical odds, payouts, smoothing, tuning,
individual rider features or selection optimization. Preserve ties.
"""
import argparse,csv,gzip,hashlib,itertools,json,math
from pathlib import Path
from collections import Counter,defaultdict
import numpy as np
from final_odds_audit import loadyear,REF
from loto_frozen_2026_actual_odds import rows
BETS={"trifecta":"3連単","trio":"3連複"}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def support(n):return "1-4" if n<5 else "5-9" if n<10 else "10-19" if n<20 else "20-49" if n<50 else "50-99" if n<100 else "100-199" if n<200 else "200+"
def ranks(x,descending=False):
    order=np.argsort(-x if descending else x,kind="stable");s=x[order]
    starts=np.r_[0,np.flatnonzero(s[1:]!=s[:-1])+1];ends=np.r_[starts[1:],len(x)]
    r=np.empty(len(x),float);r[order]=np.repeat((starts+ends+1)/2,ends-starts)
    return r
def write(p,rr):
    with p.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rr[0]));w.writeheader();w.writerows(rr)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    H=defaultdict(Counter);N=Counter();cards={};yc=Counter()
    for r,c,cars in rows(a.source):
        y=int(r["race_date"][:4]);yc[y]+=1
        if y==2026:
            cards[r["race_id"]]=(r["race_date"],c,cars);continue
        assert 2015<=y<=2025
        N[c]+=1
        for b in BETS:
            ss=r["winning_selections"][b];assert ss and len(ss)==len(set(ss));H[b,c].update(ss)
    assert sum(N.values())==238721 and len(cards)==22928
    frozen=out/"frozen_history.jsonl.gz"
    with gzip.open(frozen,"wt",encoding="utf-8") as f:
        for c,n in sorted(N.items()):
            f.write(json.dumps([c,n,{b:dict(H[b,c]) for b in BETS}],separators=(",",":"))+"\n")
    hsha=sha(frozen)
    # Frozen group assignment. Market ranks by actual final price; ties use
    # average ranks. Market bands fixed in advance (deciles of legal universe).
    # Within each band: zero-history distinct; positive hits split by
    # midrank tertiles. If all positive counts tie, assigned middle.
    # Also separate global historical rank among all legal combinations.
    op=loadyear(2026);seen=set();audit=Counter()
    fp=out/"frozen_groups.jsonl.gz"
    with gzip.open(op,"rt",encoding="utf-8") as f,gzip.open(fp,"wt",encoding="utf-8",compresslevel=3) as g:
        for l in f:
            o=json.loads(l);rid=o["race_id"];audit["odds_rows"]+=1
            if rid not in cards:continue
            assert rid not in seen;seen.add(rid)
            date,c,cars=cards[rid];n=N[c]
            for b,jp in BETS.items():
                ss=["-".join(s) for s in (itertools.permutations(cars,3) if b=="trifecta" else itertools.combinations(cars,3))]
                raw=o["odds"][jp];book={k.replace("=","-"):v for k,v in raw.items()}
                assert len(book)==len(raw)==len(ss) and set(book)==set(ss)
                odds=np.array([book[s] for s in ss],float);assert np.isfinite(odds).all() and (odds>=1).all()
                k=len(ss);p=1/odds;p/=p.sum()
                count=np.array([H[b,c][s] for s in ss],int);assert (count<=n).all()
                market=np.minimum(9,((ranks(odds)-.5)*10/k).astype(int))
                hist=np.zeros(k,dtype=int)
                for mb in range(10):
                    ids=np.where((market==mb)&(count>0))[0]
                    if len(ids):
                        hist[ids]=1+np.minimum(2,((ranks(count[ids])-.5)*3/len(ids)).astype(int))
                hp=count/n if n else np.zeros(k)
                # Integer codes: 0 unseen, 1 lower, 2 middle, 3 upper positive frequency.
                g.write(json.dumps([rid,date,b,c,n,ss,odds.tolist(),p.tolist(),count.tolist(),market.tolist(),hist.tolist()],separators=(",",":"))+"\n")
                audit[b+":valid"]+=1;audit[b+":no_history"]+=int(n==0)
    assert len(seen)==10302 and audit["trifecta:valid"]==audit["trio:valid"]==10302
    fsha=sha(fp);assert sha(frozen)==hsha
    print("GROUPS_FROZEN",fsha,json.dumps(dict(audit)),flush=True)
    del H,N
    # Open results only after all group assignments were fixed.
    truth={}
    for r,c,cars in rows(a.source):
        if r["race_id"] in seen and r["race_date"].startswith("2026-"):
            truth[r["race_id"]]={b:{s:r["payouts"][b][s] for s in r["winning_selections"][b]} for b in BETS}
    assert set(truth)==seen
    M=defaultdict(Counter);base=defaultdict(Counter)
    with gzip.open(fp,"rt",encoding="utf-8") as f:
        for l in f:
            rid,date,b,c,n,ss,odds,p,count,market,hist=json.loads(l)
            paid=truth[rid][b];assert paid and set(paid)<=set(ss)
            y=np.array([paid.get(s,0) for s in ss]);hit=(y>0);p=np.array(p);count=np.array(count);market=np.array(market);hist=np.array(hist);odds=np.array(odds)
            # Reproduce original selection exactly, as an independent integrity check.
            if n:
                old=count*np.rint(10*odds).astype(np.int64)>10*n
                base[b]["tickets"]+=int(old.sum());base[b]["payout"]+=int(y[old].sum())
            else:continue
            sb=support(n);hp=count/n
            for mb in range(10):
                for h in range(4):
                    mask=(market==mb)&(hist==h)
                    if not mask.any():continue
                    # Normalized inverse odds baseline is not a true probability,
                    # especially for dead heats. Report expected hits as benchmark.
                    for cohort,g in (("all","all"),("support",sb),("month",date[:7]),("support_month",sb+"/"+date[:7])):
                        v=M[b,cohort,g,mb,h]
                        v["races"]+=1;v["combinations"]+=int(mask.sum());v["hits"]+=int(hit[mask].sum());v["market_mass"]+=float(p[mask].sum());v["history_mass"]+=float(hp[mask].sum());v["payout_yen"]+=int(y[mask].sum())
    assert base["trifecta"]=={"tickets":235072,"payout":16145610},dict(base["trifecta"])
    assert base["trio"]=={"tickets":86810,"payout":5308500},dict(base["trio"])
    assert sha(fp)==fsha and sha(frozen)==hsha
    rr=[]
    for (b,co,g,mb,h),v in sorted(M.items()):
        rr.append(dict(bet=b,cohort=co,group=g,market_decile=mb+1,history_group=("unseen","lower","middle","upper")[h],**v,actual_over_market=v["hits"]/v["market_mass"],actual_over_history=v["hits"]/v["history_mass"] if v["history_mass"] else None,roi_pct=v["payout_yen"]/v["combinations"]))
    write(out/"market_history_cells.csv",rr)
    # Compare upper/lower only WITHIN the same market decile. Aggregate using
    # matched market mass, never raw cross-decile hit rates. No search for
    # profitable thresholds; summarize directional incremental information.
    pair=[]
    for (b,co,g,mb,h),v in sorted(M.items()):
        if h!=3:continue
        lo=M.get((b,co,g,mb,1))
        if not lo:continue
        pair.append(dict(bet=b,cohort=co,group=g,market_decile=mb+1,upper_hits=v["hits"],upper_expected=v["market_mass"],lower_hits=lo["hits"],lower_expected=lo["market_mass"],upper_n=v["combinations"],lower_n=lo["combinations"],upper_ratio=v["hits"]/v["market_mass"],lower_ratio=lo["hits"]/lo["market_mass"]))
    write(out/"paired_deciles.csv",pair)
    summary={"source_year_counts":dict(yc),"baseline_reproduced":True,"odds_ref":REF,"odds_sha256":sha(op),"frozen_history_sha256":hsha,"frozen_groups_sha256":fsha,"audit":dict(audit),"all_cells":[r for r in rr if r["cohort"]=="all"],"support_pairs":[r for r in pair if r["cohort"]=="support"],"all_pairs":[r for r in pair if r["cohort"]=="all"],"note":"Exploratory descriptive test of incremental historical information conditional on market-rank stratum; final odds, no prospective validation, no wagering rule. Within-stratum ranks can still differ in absolute market odds; market mass adjusts this approximately."}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print("VERIFIED_SUMMARY",json.dumps(summary,separators=(",",":")),flush=True)
if __name__=="__main__":main()
