#!/usr/bin/env python3
"""Exact ordered-within-line, unordered-between-lines composition census."""
import csv, gzip, io, json, os, re, sys, time, unicodedata, zipfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import quote
from itertools import combinations

OWNER="yuhevita-wq"
REPO=OWNER+"/keirin-market-analysis-"
OUT=Path("composition-results")
OUT.mkdir(exist_ok=True)
BET={"2車単":"exacta","2車複":"quinella","ワイド":"wide","3連複":"trio","3連単":"trifecta","2枠単":"frame_exacta","2枠複":"frame_quinella"}
UNORDERED={"quinella","wide","trio","frame_quinella"}
SIZES={"exacta":2,"quinella":2,"wide":2,"trio":3,"trifecta":3,"frame_exacta":2,"frame_quinella":2}
AUDIT=Counter()
ERRORS=[]
def norm(s):
    return unicodedata.normalize("NFKC",str(s or "")).strip()
def canonical(s):
    s=norm(s)
    s=re.sub(r"\s+","",s)
    s=s.replace("／","/").replace("－","-").replace("−","-").replace("–","-")
    if not re.fullmatch(r"[1-9](?:-?[1-9])*(?:/[1-9](?:-?[1-9])*)*",s):
        return None
    groups=tuple(sorted(tuple(int(c) for c in g if c.isdigit()) for g in s.split("/")))
    cars=[c for g in groups for c in g]
    if len(cars)!=len(set(cars)) or len(cars)<3: return None
    return "/".join("".join(map(str,g)) for g in groups)
def keycars(key): return "".join(sorted(key.replace("/","")))
def combination(s,b):
    s=norm(s)
    if not re.fullmatch(r"[1-9](?:[-=－−・ ]?[1-9]){"+str(SIZES[b]-1)+r"}",s): return None
    a=[c for c in s if c.isdigit()]
    if b not in ("frame_exacta","frame_quinella") and len(set(a))!=len(a): return None
    if b.startswith("frame_") and any(int(c)>6 for c in a): return None
    return "-".join(sorted(a) if b in UNORDERED else a)
def assert_tests():
    assert canonical("1-2-3/4-5/6-7")==canonical("6-7/1-2-3/4-5")=="123/45/67"
    assert canonical("321/45/67")!="123/45/67"
    assert canonical("1-2/2-3") is None
    assert canonical("1-2-3/4/5-6-7")=="123/4/567"
    assert combination("7=2","quinella")=="2-7"
    assert combination("7-2","exacta")=="7-2"
    assert combination("4=4","frame_quinella")=="4-4"
def get(url,api=False):
    headers={"User-Agent":"car-line-composition-research"}
    if api and os.getenv("GH_TOKEN"): headers["Authorization"]="Bearer "+os.environ["GH_TOKEN"]
    for i in range(4):
        try:
            with urlopen(Request(url,headers=headers),timeout=120) as r: return r.read()
        except Exception:
            if i==3: raise
            time.sleep(2**i)
def api(path): return json.loads(get("https://api.github.com/repos/"+REPO+"/"+path,True))
def raw(ref,path): return get("https://raw.githubusercontent.com/"+REPO+"/"+ref+"/"+quote(path,safe="/"))
def csvrows(data):
    if data[:2]==b"\x1f\x8b": data=gzip.decompress(data)
    return csv.DictReader(io.StringIO(data.decode("utf-8-sig"),newline=""))
def filetype(p):
    n=p.rsplit("/",1)[-1].removesuffix(".gz")
    return n.removesuffix(".csv") if n in ("races.csv","entries.csv","results.csv","payouts.csv") else None
def discover(ref):
    roots=["data/2023","data/2024","data/2025","data/2026_h1","data/2026_future_block1",
           "data/a_class_12","data/a3_challenge","data/grade_races","data/rider_condition_2026_backfill",
           "data/rider_condition_gap_2026"]
    # Include November folders if actually present; no assumption about their availability.
    listing=api("contents/data?ref="+ref)
    roots+=["data/"+x["name"] for x in listing if x["type"]=="dir" and re.search(r"2026.*(?:nov|11)|nov.*2026",x["name"],re.I)]
    sources=[]
    for root in sorted(set(roots)):
        print("discover",root,flush=True)
        try:
            tree=api("contents/"+root+"?ref="+ref)
            for item in tree:
                if item["type"]=="dir":
                    response=api("git/trees/"+item["sha"]+"?recursive=1")
                    if response.get("truncated"): raise RuntimeError("truncated tree "+item["path"])
                    candidates=[(item["path"]+"/"+x["path"],x.get("size",0)) for x in response["tree"] if x["type"]=="blob"]
                else: candidates=[(item["path"],item.get("size",0))]
                for p,size in candidates:
                    if size and (filetype(p) or (root=="data/grade_races" and p.endswith(".zip"))):
                        sources.append(p)
        except Exception as e:
            ERRORS.append({"source":root,"error":str(e)})
    return sorted(set(sources))
def empty():
    return {"dates":set(),"keys":set(),"cars":set(),"ranks":defaultdict(set),"paid":defaultdict(dict),"badpay":set()}
def ingest(rows,kind,local):
    for r in rows:
        rid=norm(r.get("race_id"))
        if not rid: continue
        date=norm(r.get("race_date"))
        a=local[rid]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}",date): a["dates"].add(date)
        if kind in ("races","entries"):
            key=canonical(r.get("predicted_line_formation"))
            if key: a["keys"].add(key)
            if kind=="entries":
                car=norm(r.get("car_no"))
                if re.fullmatch("[1-9]",car): a["cars"].add(car)
        elif kind=="results":
            car=norm(r.get("car_no"))
            rank=norm(r.get("finish_position"))
            if re.fullmatch("[1-9]",car) and rank in ("1","2","3"): a["ranks"][int(rank)].add(car)
        elif kind=="payouts":
            b=BET.get(norm(r.get("ticket_type"))) or norm(r.get("bet_code"))
            if b not in SIZES or norm(r.get("status"))!="paid": continue
            sel=combination(r.get("combination"),b)
            amount=norm(r.get("payout_yen")).replace(",","")
            if not sel or not amount.isdigit() or int(amount)<=0:
                a["badpay"].add(b);continue
            amount=int(amount)
            if sel in a["paid"][b] and a["paid"][b][sel]!=amount: a["badpay"].add(b)
            a["paid"][b][sel]=amount
def load(ref,path):
    local=defaultdict(empty)
    data=raw(ref,path)
    if path.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for name in z.namelist():
                kind=filetype(name)
                if kind: ingest(csvrows(z.read(name)),kind,local)
    else: ingest(csvrows(data),filetype(path),local)
    return local
def merge(a,b):
    for k in ("dates","keys","cars","badpay"): a[k].update(b[k])
    for k,v in b["ranks"].items(): a["ranks"][k].update(v)
    for bet,p in b["paid"].items():
        for sel,val in p.items():
            if sel in a["paid"][bet] and a["paid"][bet][sel]!=val: a["badpay"].add(bet)
            a["paid"][bet][sel]=val
def result_labels(a,key):
    ranks=a["ranks"]; podium=None
    if all(len(ranks.get(i,()))==1 for i in (1,2,3)):
        p=[next(iter(ranks[i])) for i in (1,2,3)]
        if len(set(p))==3 and set(p)<=set(keycars(key)): podium=p
    labels={}
    if podium:
        x,y,z=podium
        labels={"exacta":{x+"-"+y},"quinella":{"-".join(sorted([x,y]))},
                "wide":{"-".join(sorted(pair)) for pair in combinations(podium,2)},
                "trio":{"-".join(sorted(podium))},"trifecta":{"-".join(podium)}}
    # Official payouts provide labels including ties. Reject ambiguous partial payouts:
    # for normal podiums require equality; without verified podium require at least
    # three wide winning combinations. Frames are observed directly, never guessed.
    paid={}
    for bet,vals in a["paid"].items():
        if bet in a["badpay"]: continue
        if bet in labels and set(vals)!=labels[bet]:
            AUDIT["payout_result_conflict_"+bet]+=1
            continue
        if bet=="wide" and len(vals)<3: continue
        if not bet.startswith("frame_") and any(not set(s.split("-"))<=set(keycars(key)) for s in vals): continue
        labels[bet]=set(vals);paid[bet]=vals
    for bet in a["badpay"]: AUDIT["payout_conflict_"+bet]+=1
    return podium,labels,paid
def writecsv(name,fields,rows):
    with (OUT/name).open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f);w.writerow(fields);w.writerows(rows)
def evaluate(records):
    counts=defaultdict(Counter); n=Counter()
    yearly=defaultdict(Counter); yn=Counter()
    bymonth=defaultdict(list)
    for date,rid,key,podium,labels,paid in records:
        bymonth[date[:7]].append((key,labels,paid))
        for b,labels_b in labels.items():
            counts[key,b].update(labels_b);n[key,b]+=1
            yearly[date[:4],key,b].update(labels_b);yn[date[:4],key,b]+=1
    writecsv("composition_outcomes.csv",["composition","bet","selection","races","hits","hit_rate"],
             ((k,b,s,n[k,b],h,h/n[k,b]) for (k,b),c in sorted(counts.items()) for s,h in c.most_common()))
    writecsv("yearly_outcomes.csv",["year","composition","bet","selection","races","hits","hit_rate"],
             ((y,k,b,s,yn[y,k,b],h,h/yn[y,k,b]) for (y,k,b),c in sorted(yearly.items()) for s,h in c.most_common()))
    # Rolling monthly out-of-sample comparison: conditional empirical frequencies
    # versus the same available car set without line information. No future labels.
    hist=defaultdict(Counter); base=defaultdict(Counter); hn=Counter()
    metrics=defaultdict(Counter)
    for month,rows in sorted(bymonth.items()):
        for key,labels,paid in rows:
            for b,truth in labels.items():
                carset=keycars(key)
                if not hist[key,b] or not base[carset,b]: continue
                support=hn[key,b]
                band="1-4" if support<5 else "5-19" if support<20 else "20-49" if support<50 else "50+"
                for name,model in (("composition",hist[key,b]),("car_only",base[carset,b])):
                    for k in (1,3,5):
                        chosen=sorted(model,key=lambda s:(-model[s],s))[:k]
                        if len(chosen)!=k: continue
                        # Require both methods to have k candidates for paired comparison.
                        if min(len(hist[key,b]),len(base[carset,b]))<k: continue
                        m=metrics[month,b,band,name,k]
                        m["races"]+=1;m["hits"]+=bool(set(chosen)&truth)
                        if b in paid:
                            m["payout_races"]+=1;m["cost"]+=100*k
                            m["return"]+=sum(paid[b].get(s,0) for s in chosen)
        for key,labels,paid in rows:
            for b,truth in labels.items():
                hist[key,b].update(truth);base[keycars(key),b].update(truth);hn[key,b]+=1
    writecsv("monthly_holdout.csv",["month","bet","prior_examples","model","top_k","races","hits","hit_rate","payout_races","stake_yen","return_yen","historical_return_rate"],
             ((month,b,band,model,k,m["races"],m["hits"],m["hits"]/m["races"],m["payout_races"],m["cost"],m["return"],m["return"]/m["cost"] if m["cost"] else "")
              for (month,b,band,model,k),m in sorted(metrics.items())))
    pooled=defaultdict(Counter)
    for (month,b,band,model,k),m in metrics.items(): pooled[b,band,model,k].update(m)
    writecsv("holdout_summary.csv",["bet","prior_examples","model","top_k","races","hits","hit_rate","payout_races","stake_yen","return_yen","historical_return_rate"],
             ((b,band,model,k,m["races"],m["hits"],m["hits"]/m["races"],m["payout_races"],m["cost"],m["return"],m["return"]/m["cost"] if m["cost"] else "")
              for (b,band,model,k),m in sorted(pooled.items())))
    freq=Counter(r[2] for r in records)
    writecsv("composition_counts.csv",["composition","races"],freq.most_common())
    return {"unique_compositions":len(freq),"repeated_compositions":sum(v>=2 for v in freq.values()),"races_in_repeated_compositions":sum(v for v in freq.values() if v>=2),"races_by_year":dict(Counter(r[0][:4] for r in records)),"races_by_bet":dict(Counter(b for r in records for b in r[4])),"paid_races_by_bet":dict(Counter(b for r in records for b in r[5]))}
def main():
    assert_tests()
    ref=api("branches/main")["commit"]["sha"]
    paths=discover(ref)
    if not paths: raise RuntimeError("No sources found")
    print("source count",len(paths),flush=True)
    allr=defaultdict(empty);good=[]
    def task(p):
        try:return p,load(ref,p),None
        except Exception as e:return p,None,str(e)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for p,local,error in pool.map(task,paths):
            if error: ERRORS.append({"source":p,"error":error})
            else:
                for rid,a in local.items(): merge(allr[rid],a)
                good.append(p)
            print("loaded",p,"error" if error else len(local),flush=True)
    records=[]
    for rid,a in allr.items():
        if len(a["dates"])!=1: AUDIT["missing_or_conflicting_date"]+=1;continue
        if len(a["keys"])!=1: AUDIT["missing_or_conflicting_composition"]+=1;continue
        key=next(iter(a["keys"]))
        if set(keycars(key))!=a["cars"]: AUDIT["entry_car_set_mismatch"]+=1;continue
        date=next(iter(a["dates"]))
        podium,labels,paid=result_labels(a,key)
        if not labels: AUDIT["missing_result_labels"]+=1;continue
        records.append((date,rid,key,podium,labels,paid))
    records.sort()
    with gzip.open(OUT/"one_race_one_row.csv.gz","wt",encoding="utf-8",newline="") as f:
        w=csv.writer(f);w.writerow(["race_id","race_date","composition","podium","winning_selections_json","payouts_json"])
        for d,r,k,p,l,paid in records: w.writerow([r,d,k,"-".join(p or []),json.dumps({b:sorted(s) for b,s in l.items()},sort_keys=True),json.dumps(paid,sort_keys=True)])
    summary={"source_commit":ref,"source_files_found":len(paths),"source_files_loaded":len(good),"source_errors":ERRORS,"raw_unique_race_ids":len(allr),"eligible_races":len(records),"exclusions_and_warnings":dict(AUDIT),"source_files":good}
    if records: summary.update(evaluate(records))
    (OUT/"audit.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in summary.items() if k!="source_files"},ensure_ascii=False),flush=True)
    if not records or not good: raise RuntimeError("No eligible races")
    if ERRORS: print("WARNING: partial data coverage; see audit.json",flush=True)
if __name__=="__main__": main()
