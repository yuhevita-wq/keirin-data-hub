#!/usr/bin/env python3
"""Reproducible frozen 2015-2025 empirical return test on 2026.
No odds, imputation, smoothing, tuning, or outcome-dependent selection.
Official payouts per 100 yen only; two passes with a frozen rules file in between."""
import argparse,csv,gzip,json,hashlib
from pathlib import Path
from collections import Counter,defaultdict
BETS=("trifecta","trio","exacta","quinella","wide","frame_exacta","frame_quinella")
def rows(path):
    seen=set()
    with gzip.open(path,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);rid=r["race_id"]
            assert rid not in seen and r["usable_normal"] and not r.get("absence_cars") and not r.get("competition_composition")
            seen.add(rid)
            c="/".join(sorted(r["composition"].split("/")))
            cars=c.replace("/","");assert len(cars)==len(set(cars))==r["field_size"]
            yield r,c
    assert len(seen)==261649
def group(n):
    return "0" if n==0 else "1-4" if n<5 else "5-9" if n<10 else "10-19" if n<20 else "20-49" if n<50 else "50-99" if n<100 else "100+"
def write(path,head,records):
    with path.open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(head);w.writerows(records)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    src=Path(a.source);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    N=Counter();P=defaultdict(Counter);H=defaultdict(Counter);years=Counter();labels=Counter()
    for r,c in rows(src):
        year=int(r["race_date"][:4]);years[year]+=1
        if year==2026:continue # No 2026 labels or payouts read in training.
        assert 2015<=year<=2025
        for b,ss in r["winning_selections"].items():
            if b not in BETS or not ss:continue
            assert len(ss)==len(set(ss))
            N[b,c]+=1;labels[b]+=1
            for s in ss:
                p=r["payouts"][b][s];assert isinstance(p,int) and p>0
                P[b,c][s]+=p;H[b,c][s]+=1
    assert years[2026]==22928 and sum(years.values())-years[2026]==238721
    assert labels["trifecta"]==labels["trio"]==238721
    print("TRAIN_COUNTS",json.dumps(dict(years)),flush=True)
    # 100% raw return = 133.333...% of the 75% benchmark.
    # Exactly equivalent integer comparison: sum paid yen > 100 * eligible historical races.
    # Secondary diagnostic 75%-100% historical returns, not an additional purchase rule.
    rules=defaultdict(list)
    with (out/"frozen_rules.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.writer(f);w.writerow(["bet","composition","selection","rule","train_races","train_hits","train_payout_yen","train_occurrence_pct","train_mean_paid_multiplier","train_return_pct"])
        for (b,c),v in sorted(P.items()):
            n=N[b,c]
            for s,p in sorted(v.items()):
                h=H[b,c][s];assert 0<h<=n
                rule="over100" if p>100*n else "75to100" if p>75*n else None
                if rule:
                    w.writerow([b,c,s,rule,n,h,p,100*h/n,p/(100*h),p/n])
    digest=hashlib.sha256((out/"frozen_rules.csv").read_bytes()).hexdigest()
    print("FROZEN_RULES_SHA256",digest,flush=True)
    # Re-read immutable rules from disk. 2026 cannot change this file.
    with (out/"frozen_rules.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rules[r["bet"],r["composition"],r["rule"]].append((r["selection"],int(r["train_payout_yen"]),int(r["train_races"])))
    del P,H
    M=defaultdict(Counter);ledger=Counter();test_count=0
    with gzip.open(out/"test_race_ledger.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(["race_id","race_date","bet","composition","rule","train_races","selected_combinations_json","official_winning_payouts_json","tickets","hits","actual_payout_yen"])
        for r,c in rows(src):
            if not r["race_date"].startswith("2026-"):continue
            test_count+=1;month=r["race_date"][:7];field=str(r["field_size"])
            for b,ss in r["winning_selections"].items():
                if b not in BETS or not ss:continue
                assert len(ss)==len(set(ss))
                n=N[b,c];paid={s:r["payouts"][b][s] for s in ss}
                for v in paid.values():assert isinstance(v,int) and v>0
                for rule in ("over100","75to100"):
                    sel=rules.get((b,c,rule),());assert all(t[2]==n for t in sel)
                    hits=sum(s in paid for s,p,k in sel);pay=sum(paid.get(s,0) for s,p,k in sel);k=len(sel)
                    assert hits<=k
                    for cohort,g in (("all","all"),("support",group(n)),("month",month),("field",field)):
                        v=M[b,rule,cohort,g];v["eligible"]+=1;v["known"]+=int(n>0);v["selected_races"]+=int(k>0);v["tickets"]+=k;v["hit_races"]+=int(hits>0);v["hits"]+=hits;v["payout_yen"]+=pay
                        v["historical_predicted_yen"]+=sum(p/nn for s,p,nn in sel)
                    ledger[b,rule,"tickets"]+=k;ledger[b,rule,"payout"]+=pay
                    w.writerow([r["race_id"],r["race_date"],b,c,rule,n,json.dumps([s for s,p,nn in sel],separators=(",",":")),json.dumps(paid,separators=(",",":")),k,hits,pay])
    assert test_count==22928 and hashlib.sha256((out/"frozen_rules.csv").read_bytes()).hexdigest()==digest
    result=[]
    for (b,rule,cohort,g),v in sorted(M.items()):
        t=v["tickets"];row=dict(v,bet=b,rule=rule,cohort=cohort,group=g,stake_yen=100*t,profit_yen=v["payout_yen"]-100*t,roi_pct=v["payout_yen"]/t if t else None,hit_race_pct=100*v["hit_races"]/v["selected_races"] if v["selected_races"] else None,train_implied_roi_pct=v["historical_predicted_yen"]/t if t else None)
        if cohort=="all":
            assert t==ledger[b,rule,"tickets"] and v["payout_yen"]==ledger[b,rule,"payout"]
        result.append(row)
    for b in BETS:
        for rule in ("over100","75to100"):
            for metric in ("eligible","tickets","hits","payout_yen"):
                assert M[b,rule,"all","all"][metric]==sum(v[metric] for (bb,rr,co,g),v in M.items() if bb==b and rr==rule and co=="support")
    assert M["trifecta","over100","all","all"]["eligible"]==22928 and M["trio","over100","all","all"]["eligible"]==22928
    with (out/"metrics.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(result[0]));w.writeheader();w.writerows(result)
    summary={"source_run":48209865300,"source_artifact_id":16251197268,"source_sha256":hashlib.sha256(src.read_bytes()).hexdigest(),"train_years":"2015-2025","test_year":2026,"year_counts":dict(years),"train_races":238721,"test_races":22928,"training_labelled_by_bet":dict(labels),"frozen_rules_sha256":digest,"no_odds":True,"no_imputation":True,"no_2026_training":True,"all":[r for r in result if r["cohort"]=="all"],"support":[r for r in result if r["cohort"]=="support" and r["rule"]=="over100"],"assumptions":"Fixed 100 yen per selection for historical return calculation only; no ticket limits, no minimum history; verified per-bet labels only; all officially paid selections including ties; zero-hit historical selections cannot qualify. Published historical payout only, no future odds or new model."}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print("VERIFIED_SUMMARY",json.dumps(summary),flush=True)
if __name__=="__main__":main()
