#!/usr/bin/env python3
"""Cross-tabulate actual prior frozen test ledger. No new selection rule or threshold optimization."""
import argparse,csv,gzip,json
from collections import defaultdict,Counter
from pathlib import Path
from decimal import Decimal
N=(1,5,10,20,50,100,200)
E=(100,110,125,150,200,300,500,1000,2000,5000,10000)
def band(v,edges):
    return max(x for x in edges if x<=v)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--ledger",required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    agg=defaultdict(Counter);race_sets=defaultdict(set);hits=defaultdict(set);all_races=defaultdict(set);seen=set()
    with gzip.open(a.ledger,"rt",encoding="utf-8") as f:
        for line in f:
            r=json.loads(line);b=r["bet"];rid=r["race_id"];n=r["past_n"];assert (b,rid) not in seen;seen.add((b,rid))
            nb=band(n,N) if n else 0
            all_races[b,nb].add(rid)
            paid=r["official_payouts"];ps=r["picks"]
            assert len(ps)==r["tickets"] and sum(paid.get(p["selection"],0) for p in ps)==r["actual_payout_yen"]
            for p in ps:
                h=p["past_hits"];assert p["past_n"]==n and 0<h<=n
                ev=Decimal(p["odds"])*100*h/n;assert ev>100
                y=paid.get(p["selection"],0);eb=band(ev,E)
                for k in ((b,nb,eb),(b,nb,0),(b,0,eb),(b,0,0)):
                    v=agg[k];v["tickets"]+=1;v["hits"]+=int(y>0);v["payout_yen"]+=y;v["predicted_yen"]+=float(ev);v["probability_sum"]+=h/n
                    race_sets[k].add(rid)
                    if y:hits[k].add(rid)
    assert len(seen)==20604
    for b,t,p in (("trifecta",235072,16145610),("trio",86810,5308500)):
        assert agg[b,0,0]["tickets"]==t and agg[b,0,0]["payout_yen"]==p
    rows=[]
    for (b,nb,eb),v in sorted(agg.items()):
        t=v["tickets"]
        rows.append(dict(bet=b,past_n_lower=nb,ev_lower_pct=eb,tickets=t,selected_races=len(race_sets[b,nb,eb]),hit_races=len(hits[b,nb,eb]),actual_hits=v["hits"],expected_hits=v["probability_sum"],payout_yen=v["payout_yen"],roi_pct=v["payout_yen"]/t,mean_estimated_roi_pct=v["predicted_yen"]/t,actual_ticket_hit_pct=100*v["hits"]/t,estimated_ticket_hit_pct=100*v["probability_sum"]/t,avg_tickets_per_selected_race=t/len(race_sets[b,nb,eb])))
    with (out/"mother_count_ev_cross.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    report={"n_edges":N,"ev_edges":E,"baseline_reproduced":True,"source_run":48265275582,"note":"Disjoint descriptive bins, zero denotes total in output. No threshold chosen. 2026 final odds, no model changes.","rows":rows}
    (out/"summary.json").write_text(json.dumps(report,indent=2))
    for r in rows:print("CELL",json.dumps(r),flush=True)
    print("AUDIT_OK",len(seen),len(rows),flush=True)
if __name__=="__main__":main()
