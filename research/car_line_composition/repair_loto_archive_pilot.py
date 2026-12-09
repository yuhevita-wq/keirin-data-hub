import gzip,json,sys
from pathlib import Path
from repair_loto_archive_v2 import repair,selftest,Client
selftest()
cases=json.loads(Path(sys.argv[2]).read_text());wanted={x["race_id"] for x in cases}
records={}
with gzip.open(sys.argv[1],"rt",encoding="utf-8") as f:
    for l in f:
        r=json.loads(l)
        if r["race_id"] in wanted:records[r["race_id"]]=r
assert set(records)==wanted
client=Client(2);out={}
for rid,r in sorted(records.items()):
    try:q=repair(r,client)
    except PermissionError:raise
    except Exception as e:q={"race_id":rid,"repair_status":"unresolved","error":str(e)}
    out[rid]=q
    print("CASE",rid,q["repair_status"],q.get("composition"),q.get("competition_composition"),q.get("winning_selections"),q.get("error"),flush=True)
Path("pilot_repaired.json").write_text(json.dumps(out,ensure_ascii=False,indent=2))
assert out["7420260217020004"]["repair_status"]=="excluded_prestart_absence",out["7420260217020004"]
assert out["1320190215020010"]["usable_normal"],out["1320190215020010"]
assert out["8620251102010001"]["usable_normal"] and out["8620251102010001"]["dead_heat_top3"],out["8620251102010001"]
assert out["2220160113020003"]["usable_contest"] and not out["2220160113020003"]["usable_normal"],out["2220160113020003"]
print("PILOT_OK",flush=True)
