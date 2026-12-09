#!/usr/bin/env python3
"""Frozen 2015-2025 exact car-line empirical probabilities x actual 2026 final whole-book odds.
No historical payout or odds in training; no 2026 results in selection; no inferred prices.
Equal 100 yen hypothetical stakes, all p*odds > 1, no minimum support or point cap.
"""
import argparse,csv,gzip,json,hashlib,math,itertools
from pathlib import Path
from collections import Counter,defaultdict
from fractions import Fraction
from decimal import Decimal
from final_odds_audit import loadyear,REF
BETS={"trifecta":"3連単","trio":"3連複"}

def rows(path):
    seen=set()
    with gzip.open(path,"rt",encoding="utf-8") as f:
        for line in f:
            r=json.loads(line);rid=r["race_id"]
            assert rid not in seen and r["usable_normal"] and not r.get("absence_cars") and not r.get("competition_composition")
            seen.add(rid);c="/".join(sorted(r["composition"].split("/")));cars="".join(sorted(c.replace("/","")))
            assert len(cars)==len(set(cars))==r["field_size"]
            yield r,c,cars
    assert len(seen)==261649

def legal(cars,b):
    g=itertools.permutations(cars,3) if b=="trifecta" else itertools.combinations(cars,3)
    return {"-".join(x) for x in g}

def support(n):return "0" if n==0 else "1-4" if n<5 else "5-9" if n<10 else "10-19" if n<20 else "20-49" if n<50 else "50-99" if n<100 else "100+"
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--source",required=True);ap.add_argument("--out",required=True);a=ap.parse_args()
    src=Path(a.source);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    # Stage A: frozen counts, never read historical payout amount or odds.
    N=Counter();H=defaultdict(Counter);years=Counter();cards={};truth_count=Counter()
    for r,c,cars in rows(src):
        y=int(r["race_date"][:4]);years[y]+=1
        if y==2026:
            cards[r["race_id"]]=(r["race_date"],c,cars)
            continue
        assert 2015<=y<=2025
        for b in BETS:
            ss=r["winning_selections"][b];assert ss and len(ss)==len(set(ss)) and set(ss)<=legal(cars,b)
            N[b,c]+=1;H[b,c].update(ss);truth_count[b]+=len(ss)
    assert len(cards)==22928 and sum(years.values())-len(cards)==238721
    assert all(sum(n for (bb,c),n in N.items() if bb==b)==238721 for b in BETS)
    frozen=out/"frozen_counts.jsonl.gz"
    with gzip.open(frozen,"wt",encoding="utf-8") as f:
        for (b,c),n in sorted(N.items()):
            assert all(0<h<=n for h in H[b,c].values())
            f.write(json.dumps({"bet":b,"composition":c,"n":n,"hits":dict(H[b,c])},separators=(",",":"))+"\n")
    sha=digest(frozen);print("TRAIN_FROZEN",json.dumps({"years":dict(years),"sha256":sha,"winning_labels":dict(truth_count)}),flush=True)
    del N,H
    N={};H={}
    with gzip.open(frozen,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l);k=(r["bet"],r["composition"]);N[k]=r["n"];H[k]=r["hits"]
    # Stage B: only 2026 cards and immutable full odds. Do not use any result or payout here.
    op=loadyear(2026);books={};conflicts=set();audit=Counter()
    with gzip.open(op,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l,parse_float=Decimal);audit["odds_archive_rows"]+=1;rid=r["race_id"]
            if rid not in cards:continue
            b=r["odds"]
            if rid in books and books[rid]!=b:conflicts.add(rid)
            books[rid]=b
    audit["matched_race_ids"]=len(books);audit["conflicting_race_ids"]=len(conflicts)
    selected_path=out/"frozen_2026_selections.jsonl.gz"
    with gzip.open(selected_path,"wt",encoding="utf-8") as f:
        for rid,(date,c,cars) in sorted(cards.items()):
            for b,jp in BETS.items():
                audit[b+":source_cards"]+=1
                if rid not in books:audit[b+":no_odds"]+=1;continue
                if rid in conflicts:audit[b+":conflicting_odds"]+=1;continue
                raw=books[rid].get(jp,{})
                book={k.replace("=","-"):v for k,v in raw.items()}
                if len(book)!=len(raw) or set(book)!=legal(cars,b):audit[b+":invalid_book"]+=1;continue
                if any(not isinstance(v,(int,Decimal)) or not math.isfinite(v) or v<1 for v in book.values()):audit[b+":invalid_price"]+=1;continue
                n=N.get((b,c),0);h=H.get((b,c),{})
                picks=[]
                if n:
                    for s,v in sorted(book.items()):
                        hits=h.get(s,0)
                        # exact comparison; decimal odds and integer counts, no rounding threshold
                        if hits*v>n:picks.append({"selection":s,"odds":str(v),"past_hits":hits,"past_n":n,"probability":hits/n,"expected_return_pct":float(100*hits*v/n)})
                audit[b+":valid_book"]+=1;audit[b+":no_history"]+=int(n==0);audit[b+":selected_races"]+=int(bool(picks));audit[b+":tickets"]+=len(picks)
                f.write(json.dumps({"race_id":rid,"race_date":date,"composition":c,"field_size":len(cars),"bet":b,"past_n":n,"picks":picks},separators=(",",":"))+"\n")
    selsha=digest(selected_path);assert digest(frozen)==sha
    print("SELECTIONS_FROZEN",json.dumps({"sha256":selsha,"audit":dict(audit)}),flush=True)
    del books
    # Stage C: only after all selections are frozen, load 2026 official results and payouts.
    truth={}
    for r,c,cars in rows(src):
        if r["race_date"].startswith("2026-"):
            truth[r["race_id"]]={b:{s:r["payouts"][b][s] for s in r["winning_selections"][b]} for b in BETS}
    assert set(truth)==set(cards)
    M=defaultdict(Counter);seen=set()
    with gzip.open(selected_path,"rt",encoding="utf-8") as f,gzip.open(out/"race_ledger.jsonl.gz","wt",encoding="utf-8") as g:
        for l in f:
            r=json.loads(l);rid=r["race_id"];b=r["bet"];key=(rid,b);assert key not in seen;seen.add(key)
            paid=truth[rid][b];assert paid and all(isinstance(v,int) and v>0 for v in paid.values())
            picks=r["picks"];n=r["past_n"];k=len(picks)
            hit=sum(p["selection"] in paid for p in picks);pay=sum(paid.get(p["selection"],0) for p in picks)
            pred=sum(p["expected_return_pct"] for p in picks)
            mismatch=sum(p["selection"] in paid and abs(Decimal(p["odds"])*100-paid[p["selection"]])>11 for p in picks)
            for co,z in (("all","all"),("support",support(n)),("month",r["race_date"][:7]),("field",str(r["field_size"]))):
                v=M[b,co,z];v["races"]+=1;v["selected_races"]+=int(k>0);v["tickets"]+=k;v["hit_races"]+=int(hit>0);v["hits"]+=hit;v["payout_yen"]+=pay;v["expected_yen"]+=pred;v["winning_price_disagreement"]+=mismatch
            r.update(official_payouts=paid,tickets=k,hits=hit,actual_payout_yen=pay);g.write(json.dumps(r,separators=(",",":"))+"\n")
    assert digest(frozen)==sha and digest(selected_path)==selsha
    result=[]
    for (b,co,z),v in sorted(M.items()):
        t=v["tickets"];result.append(dict(bet=b,cohort=co,group=z,**v,stake_yen=t*100,profit_yen=v["payout_yen"]-t*100,roi_pct=v["payout_yen"]/t if t else None,expected_roi_pct=v["expected_yen"]/t if t else None,race_hit_pct=100*v["hit_races"]/v["selected_races"] if v["selected_races"] else None))
    for b in BETS:
        assert M[b,"all","all"]["races"]==audit[b+":valid_book"]>0
        assert M[b,"all","all"]["tickets"]==audit[b+":tickets"]
        for metric in ("races","tickets","payout_yen","hits"):
            assert M[b,"all","all"][metric]==sum(v[metric] for (bb,co,z),v in M.items() if bb==b and co=="support")
    fields=["bet","cohort","group","races","selected_races","tickets","hit_races","hits","payout_yen","expected_yen","winning_price_disagreement","stake_yen","profit_yen","roi_pct","expected_roi_pct","race_hit_pct"]
    with (out/"metrics.csv").open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(result)
    summary={"train_years":"2015-2025","train_races":238721,"test_cards":22928,"odds_ref":REF,"odds_sha256":digest(op),"odds_phase":"final","source_sha256":digest(src),"frozen_counts_sha256":sha,"frozen_selections_sha256":selsha,"selection_rule":"past hits / past races * actual 2026 odds > 1","past_payouts_used":False,"past_odds_used":False,"test_results_used_for_selection":False,"no_imputation":True,"audit":dict(audit),"all":[r for r in result if r["cohort"]=="all"],"support":[r for r in result if r["cohort"]=="support"],"note":"Final odds retrospective benchmark, not executable pre-close evidence. Real official payouts, ties retained, no outcome-based removal, no minimum history."}
    (out/"summary.json").write_text(json.dumps(summary,indent=2))
    print("VERIFIED_SUMMARY",json.dumps(summary),flush=True)
if __name__=="__main__":main()
