#!/usr/bin/env python3
"""Deduplicate archive against frozen existing census; retain conflicts for review."""
import csv,gzip,json,sys,calendar
from pathlib import Path
from collections import Counter,defaultdict
from datetime import date,timedelta
def read(p):
    with gzip.open(p,"rt",encoding="utf-8-sig") as f:
        yield from (json.loads(x) for x in f)
def main():
    root,baseline,out=map(Path,sys.argv[1:]);out.mkdir(parents=True,exist_ok=True)
    with gzip.open(baseline,"rt",encoding="utf-8-sig") as f:old={r["race_id"]:r for r in csv.DictReader(f)}
    seen={};dups=[];conflicts=[];counts=defaultdict(Counter);days={}
    for f in sorted(root.glob("*/????-??-??.json")):
        a=json.loads(f.read_text());days[a["day"]]=bool(a["fetch_complete"])
    for f in sorted(root.glob("*/????-??-??.jsonl.gz")):
        for r in read(f):
            rid=r["race_id"];y=r["race_date"][:4]
            if rid in seen:
                dups.append(rid)
                if seen[rid]!=r:conflicts.append({"race_id":rid,"reason":"new archive conflict"})
                continue
            seen[rid]=r;counts[y]["source_rows"]+=1
            counts[y]["usable_line_podium"]+=int(r["usable_line_podium"])
            counts[y]["usable_payout"]+=int(r["usable_payout"])
            counts[y]["overlap_existing"]+=int(rid in old)
            if rid in old:
                o=old[rid]
                if r["usable_line_podium"] and (r["composition"]!=o["composition"] or r["podium"]!=o["podium"]):
                    conflicts.append({"race_id":rid,"reason":"line or result differs from original archive","old":o,"new":r})
            elif r["usable_line_podium"]:counts[y]["new_usable_line_podium"]+=1
    excluded={x["race_id"] for x in conflicts}
    with gzip.open(out/"new_line_podium.jsonl.gz","wt",encoding="utf-8") as f:
        for rid,r in sorted(seen.items()):
            if rid not in old and rid not in excluded and r["usable_line_podium"]:f.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")
    with gzip.open(out/"all_source_rows.jsonl.gz","wt",encoding="utf-8") as f:
        for rid,r in sorted(seen.items()):f.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")
    start=date(2012,1,1);end=date(2026,12,7);missing=[];incomplete=[]
    for i in range((end-start).days+1):
        d=(start+timedelta(days=i)).isoformat()
        if d not in days:missing.append(d)
        elif not days[d]:incomplete.append(d)
    report={"baseline_races":len(old),"source_unique_races":len(seen),"new_usable_races":sum(rid not in old and rid not in excluded and r["usable_line_podium"] for rid,r in seen.items()),"by_year":{y:dict(c) for y,c in sorted(counts.items())},"missing_dates":missing,"incomplete_dates":incomplete,"duplicate_ids":dups,"conflicts":conflicts,"complete":not missing and not incomplete and not conflicts}
    (out/"audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print("AUDIT",json.dumps({k:v for k,v in report.items() if k not in ("conflicts","duplicate_ids","missing_dates","incomplete_dates")},ensure_ascii=False))
    if not seen:raise RuntimeError("no collected records")
if __name__=="__main__":main()
