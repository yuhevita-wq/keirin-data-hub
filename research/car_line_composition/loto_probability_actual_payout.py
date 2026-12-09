#!/usr/bin/env python3
"""Relate step-1 pre-race probabilities to actual winning payouts.
No odds archive, no EV, no wager simulation, no model changes.
Reconstruct monthly probabilities using the exact saved model choices.
One observation per officially paid winning selection; ties retained.
"""
import argparse,csv,gzip,json,math
from collections import defaultdict,Counter
from pathlib import Path
import numpy as np
from learn_loto_step1 import BETS,canonical,universe,empty,probs,support

# Fixed descriptive bins in probability percent, not purchase rules.
P=np.array([0,.01,.05,.1,.2,.5,1,2,3,5,7.5,10,15,20,30,40,50,60,80,100,101],float)
PAY=np.array([0,500,1000,2000,3000,5000,10000,20000,30000,50000,100000,np.inf])
def save(path,head,rows):
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(head);w.writerows(rows)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--step1",required=True);ap.add_argument("--bet",choices=BETS,required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    bet=a.bet;out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    prior=Path(a.step1);summary=json.loads((prior/"summary.json").read_text());trace=json.loads((prior/"model_choices.json").read_text())
    choice={(r["month"],r["field_size"]):r["frozen_2026"] if r["month"][:4]=="2026" else r["chosen_from_prior"] for r in trace}
    months=defaultdict(list);counts=Counter();seen=set()
    with gzip.open(a.source,"rt",encoding="utf-8") as f:
        for line in f:
            r=json.loads(line);rid=r["race_id"];assert rid not in seen;seen.add(rid)
            assert r["usable_normal"] and not r.get("absence_cars") and not r.get("competition_composition")
            counts["source"]+=1
            sels=r["winning_selections"].get(bet)
            if not sels:continue
            comp,cars=canonical(r["composition"])
            if bet.startswith("frame_") and cars!="123456789":continue
            paid=r["payouts"][bet]
            assert all(s in paid and int(paid[s])>0 for s in sels)
            months[r["race_date"][:7]].append((rid,r["race_date"],comp,cars,[(s,int(paid[s])) for s in sels],bool(r["dead_heat_top3"])))
            counts["labelled"]+=1;counts["winning_labels"]+=len(sels)
    assert counts["labelled"]==summary["counts"]["labelled"] and counts["winning_labels"]==summary["counts"]["winning_labels"]
    exact={};glob={};stats=defaultdict(list);joint=defaultdict(Counter);year=defaultdict(list);sc=defaultdict(lambda:np.zeros(3))
    with gzip.open(out/"winning_probability_payout.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(["race_id","race_date","field_size","composition","selection","probability_pct","official_payout_yen_per_100","prior_exact_races","model","dead_heat_top3"])
        for m,rows in sorted(months.items()):
            pending={};cache={}
            for rid,date,comp,cars,sels,tie in rows:
                keys,idx=universe(cars,bet);K=len(keys);field=len(cars)
                if comp not in cache:
                    ne,e=exact.get(comp,empty(K));ng,g=glob.get(cars,empty(K));model=choice[m,field]
                    cache[comp]=(ne,model,probs(e,ne,g,ng,bet)[model])
                ne,model,p=cache[comp]
                h=np.zeros(K,dtype=np.int32)
                for s,v in sels:
                    i=idx[s];h[i]=1;pp=float(p[i])*100
                    assert 0<=pp<=100+1e-9
                    pp=min(pp,100.)
                    b=int(np.searchsorted(P,pp,side="right")-1);j=int(np.searchsorted(PAY,v,side="right")-1)
                    w.writerow([rid,date,field,comp,s,format(pp,".12g"),v,ne,model,int(tie)])
                    for period in ("all",m[:4]):
                        for size in (0,field):
                            stats[period,size,b].append((pp,v))
                            joint[period,size,b][j]+=1
                    year[m[:4]].append((pp,v))
                # Reproduce step-1 validation metric (binary per combination, ties retained).
                q=np.clip(p,1e-9,1-1e-9);loss=-np.sum(h*np.log(q)+(1-h)*np.log1p(-q))
                sc[m[:4]]+=np.array([1,loss,h[int(np.argmax(q))]])
                if comp not in pending:pending[comp]=empty(K)
                pending[comp][0]+=1;pending[comp][1]+=h
            for comp,(n,h) in pending.items():
                cars=canonical(comp)[1]
                for hist,k in ((exact,comp),(glob,cars)):
                    if k not in hist:hist[k]=empty(len(h))
                    hist[k][0]+=n;hist[k][1]+=h
            print("MONTH",bet,m,len(rows),flush=True)
    # Exact reproduction of frozen 2026 result, prior monthly adaptive estimates elsewhere.
    ref=summary["2026"]["frozen_2026_exact"];n,loss,hit=sc["2026"]
    assert n==ref["races"] and math.isclose(loss/n,ref["logloss"],rel_tol=1e-10) and math.isclose(hit/n,ref["top1_hit_rate"],rel_tol=1e-10),(n,loss/n,hit/n,ref)
    assert sum(len(v) for k,v in stats.items() if k[0]=="all" and k[1]==0)==counts["winning_labels"]
    def desc(v):
        a=np.array(v,float);p=a[:,0];pay=a[:,1]
        return [len(v),p.mean(),pay.mean(),*np.quantile(pay,[.1,.25,.5,.75,.9]),pay.min(),pay.max(),(pay>=10000).mean(),(pay>=30000).mean()]
    head=["period","field_size","prob_pct_lower_inclusive","prob_pct_upper_exclusive","winning_observations","mean_probability_pct","mean_payout_yen","p10_yen","p25_yen","median_yen","p75_yen","p90_yen","min_yen","max_yen","share_ge_10000","share_ge_30000"]
    data=[[*k[:2],P[k[2]],P[k[2]+1],*desc(v)] for k,v in sorted(stats.items())]
    save(out/"probability_payout_summary.csv",head,data)
    save(out/"probability_payout_joint.csv",["period","field_size","prob_pct_lower","prob_pct_upper","payout_lower_yen","payout_upper_yen","winning_observations"],([*k[:2],P[k[2]],P[k[2]+1],PAY[j],PAY[j+1],n] for k,c in sorted(joint.items()) for j,n in sorted(c.items())))
    def corr(v):
        x=np.array(v,float)
        # Correlation is descriptive among winners, not all candidates.
        def ranks(a):
            order=np.argsort(a,kind="stable");z=np.empty(len(a),float);i=0
            while i<len(a):
                j=i+1
                while j<len(a) and a[order[j]]==a[order[i]]:j+=1
                z[order[i:j]]=(i+j-1)/2;i=j
            return z
        return float(np.corrcoef(ranks(x[:,0]),ranks(x[:,1]))[0,1]) if len(x)>1 and np.ptp(x[:,0]) and np.ptp(x[:,1]) else None
    report={"bet":bet,"counts":dict(counts),"step1_2026_reproduced":True,"all_years_spearman":corr([v for rows in year.values() for v in rows]),"yearly_spearman":{y:corr(v) for y,v in sorted(year.items())},"2026_probability_bands":[dict(zip(head,r)) for r in data if r[0]=="2026" and r[1]==0],"note":"Only official winning selections, payout per 100 yen, no odds archive or non-winning prices; distributions conditional on winning; no EV or return inference."}
    (out/"summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print("SUMMARY",json.dumps(report,ensure_ascii=False),flush=True)
if __name__=="__main__":main()
