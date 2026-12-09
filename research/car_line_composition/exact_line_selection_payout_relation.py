#!/usr/bin/env python3
"""Same-period empirical frequency and realized winning payout for each exact line and exact selection.
No pooled probability bins, no forecast model, no odds archive, no EV, no betting rules.
"""
import argparse,csv,gzip,json,statistics,math
from collections import defaultdict,Counter
from pathlib import Path
from learn_loto_step1 import BETS,canonical
def main():
    p=argparse.ArgumentParser();p.add_argument("--source",required=True);p.add_argument("--bet",choices=BETS,required=True);p.add_argument("--out",required=True);a=p.parse_args()
    out=Path(a.out);out.mkdir(parents=True,exist_ok=True);den=Counter();paid=defaultdict(list);counts=Counter();seen=set()
    with gzip.open(a.source,"rt",encoding="utf-8") as f:
        for line in f:
            r=json.loads(line);rid=r["race_id"];assert rid not in seen;seen.add(rid)
            assert r["usable_normal"] and not r.get("absence_cars") and not r.get("competition_composition")
            counts["source"]+=1
            ss=r["winning_selections"].get(a.bet)
            if not ss:continue
            c,cars=canonical(r["composition"])
            # Keep all verified published bet labels, including frame labels where offered.
            assert len(ss)==len(set(ss));counts["labelled_races"]+=1;counts["winning_records"]+=len(ss)
            for period in ("2015-2026",r["race_date"][:4]):
                den[period,c]+=1
                for s in ss:
                    v=int(r["payouts"][a.bet][s]);assert v>0
                    paid[period,c,s].append(v)
    assert counts["source"]==261649
    if a.bet in ("trifecta","trio"):assert counts["labelled_races"]==261649
    assert sum(n for (p,c),n in den.items() if p=="2015-2026")==counts["labelled_races"]
    assert sum(len(v) for (p,c,s),v in paid.items() if p=="2015-2026")==counts["winning_records"]
    # Every record keeps its exact identity. Zero-hit selections have no observed payout.
    columns=["period","composition","selection","labelled_races","winning_races","empirical_occurrence_pct","mean_paid_multiplier","median_paid_multiplier","min_paid_multiplier","max_paid_multiplier","p25_paid_multiplier","p75_paid_multiplier","official_payouts_yen_json"]
    def row(k,values):
        n=den[k[:2]];assert 0<len(values)<=n
        v=sorted(values)
        def quantile(q):
            i=(len(v)-1)*q;j=int(i);return (v[j]+(v[min(j+1,len(v)-1)]-v[j])*(i-j))/100
        return [*k,n,len(v),100*len(v)/n,statistics.mean(v)/100,statistics.median(v)/100,v[0]/100,v[-1]/100,quantile(.25),quantile(.75),json.dumps(v,separators=(",",":"))]
    with gzip.open(out/"exact_line_selection_payout.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(columns)
        for k,v in sorted(paid.items()):w.writerow(row(k,v))
    with gzip.open(out/"denominators.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(["period","composition","labelled_races"]);w.writerows([*k,n] for k,n in sorted(den.items()))
    # Within each exact composition, compare ranks across its observed selections only.
    # This is descriptive, not an out-of-sample performance or profitability test.
    def ranks(v):
        z=[0.]*len(v);order=sorted(range(len(v)),key=v.__getitem__);i=0
        while i<len(v):
            j=i+1
            while j<len(v) and v[order[j]]==v[order[i]]:j+=1
            for k in order[i:j]:z[k]=(i+j-1)/2
            i=j
        return z
    def corr(x,y):
        if len(x)<3 or len(set(x))<2 or len(set(y))<2:return ""
        return statistics.correlation(ranks(x),ranks(y))
    by=defaultdict(list)
    for (p,c,s),v in paid.items():by[p,c].append((len(v),statistics.mean(v)/100,statistics.median(v)/100))
    with gzip.open(out/"within_exact_line_relationship.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(["period","composition","labelled_races","observed_selections","spearman_frequency_vs_mean_paid_multiplier","spearman_frequency_vs_median_paid_multiplier"])
        for k,v in sorted(by.items()):
            x,y,z=zip(*v);w.writerow([*k,den[k],len(v),corr(x,y),corr(x,z)])
    example=sorted((row(k,v)[:-1] for k,v in paid.items() if k[:2]==("2015-2026","146/52/73")),key=lambda x:-x[4])[:10]
    report={"bet":a.bet,"counts":dict(counts),"exact_compositions":sum(p=="2015-2026" for p,c in den),"observed_exact_line_selection_cells":sum(p=="2015-2026" for p,c,s in paid),"all_and_yearly_rows":len(paid),"example_columns":columns[:-1],"example_146_52_73":example,"definition":"raw same-period occurrence count / all verified races of this exact line and bet; conditional realized winning payouts only, payout divided by 100; absent combinations have zero hits and no observed payout; no cross-line aggregation, odds, EV or model fitting"}
    (out/"summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print("SUMMARY",json.dumps(report,ensure_ascii=False),flush=True)
if __name__=="__main__":main()
