import gzip,json,sys
from collections import Counter
from pathlib import Path
root=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
seen=set();summary={};counts=Counter()
with gzip.open(out/"normal.jsonl.gz","wt",encoding="utf-8") as n,gzip.open(out/"contest.jsonl.gz","wt",encoding="utf-8") as c,gzip.open(out/"excluded_and_unresolved.jsonl.gz","wt",encoding="utf-8") as e:
    for y in range(2015,2027):
        d=root/str(y);p=d/"audit.json";f=d/"repaired.jsonl.gz"
        if not p.exists() or not f.exists():continue
        a=json.loads(p.read_text());summary[str(y)]=a["counts"];counts.update(a["counts"]);nn=0
        with gzip.open(f,"rt",encoding="utf-8") as src:
            for l in src:
                r=json.loads(l);rid=r["race_id"]
                assert rid not in seen and r["race_date"].startswith(str(y))
                seen.add(rid);nn+=1
                normal=r.get("usable_normal",False);contest=r.get("usable_contest",False)
                assert not(normal and contest)
                if normal or contest:
                    assert r["winning_selections"]["trifecta"] and r["winning_selections"]["trio"]
                    assert not r.get("absence_cars") and r["repair_status"]!="excluded_prestart_absence"
                    assert not any(x in ("欠","欠車","欠場","欠乗","出走取消","取消") for x in r.get("result_headers",[]))
                (n if normal else c if contest else e).write(l)
        assert nn==a["counts"]["source"]
report={"by_year":summary,"counts":dict(counts),"unique_rows":len(seen),"all_years_present":len(summary)==12,"complete_without_unresolved":len(summary)==12 and counts["unresolved"]==0}
(out/"audit.json").write_text(json.dumps(report,ensure_ascii=False,indent=2));print("FINAL_AUDIT",json.dumps(report,ensure_ascii=False),flush=True)
assert len(summary)==12,"missing year output"
