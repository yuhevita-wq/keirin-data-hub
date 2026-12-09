#!/usr/bin/env python3
"""Exact ordered car-line census from repaired V2 archive. No odds or model training.
All historical samples retained; no outcome-derived filtering. Per-bet denominators count verified labels, not winning rows."""
import argparse,gzip,json,sqlite3,collections,math,re
from pathlib import Path
BANDS=(0,500,1000,2000,3000,5000,10000,20000,30000,50000,100000)
BETS={"trifecta":3,"trio":3,"exacta":2,"quinella":2,"wide":2,"frame_exacta":2,"frame_quinella":2}
def key(s,field):
    g=s.split("/")
    assert all(re.fullmatch("[1-9]+",x) for x in g)
    cars="".join(g)
    assert len(cars)==field==len(set(cars))
    return "/".join(sorted(g))
def band(p):
    return max(x for x in BANDS if x<=p)
def main():
    p=argparse.ArgumentParser();p.add_argument("--source",required=True);p.add_argument("--out",required=True);a=p.parse_args()
    source=Path(a.source);out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    dest=out/"exact_line_archive.sqlite3"
    if dest.exists():dest.unlink()
    db=sqlite3.connect(dest)
    db.executescript("""
    PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
    CREATE TABLE races(race_id TEXT PRIMARY KEY, race_date TEXT NOT NULL, year INTEGER NOT NULL, category TEXT NOT NULL, composition TEXT NOT NULL, field_size INTEGER NOT NULL, race_type_raw TEXT, venue_code TEXT, dead_heat INTEGER NOT NULL, source_url TEXT);
    CREATE TABLE labels(race_id TEXT NOT NULL, bet TEXT NOT NULL, PRIMARY KEY(race_id,bet));
    CREATE TABLE winners(race_id TEXT NOT NULL,bet TEXT NOT NULL,selection TEXT NOT NULL,payout_yen INTEGER NOT NULL,payout_band INTEGER NOT NULL,PRIMARY KEY(race_id,bet,selection));
    """)
    counts=collections.Counter();seen=set();stats=collections.Counter();support=collections.Counter();monthly=collections.defaultdict(collections.Counter)
    for category in ("normal","contest"):
        rr=[];ll=[];ww=[]
        with gzip.open(source/(category+".jsonl.gz"),"rt",encoding="utf-8") as f:
            for line in f:
                r=json.loads(line);rid=r["race_id"];d=r["race_date"];field=int(r["field_size"])
                assert rid not in seen and r["usable_"+category] and not r.get("absence_cars") and not r.get("girls_by_label")
                seen.add(rid)
                k=key(r["composition"],field) if category=="normal" else r["competition_composition"]
                assert k and (category!="contest" or "(" in k)
                rr.append((rid,d,int(d[:4]),category,k,field,r.get("race_type_raw"),r.get("venue_code"),int(r["dead_heat_top3"]),r.get("source_url")))
                labels=r["winning_selections"];assert "trifecta" in labels and "trio" in labels
                for b,ss in labels.items():
                    assert b in BETS and len(ss)==len(set(ss)) and ss
                    ll.append((rid,b))
                    for s in ss:
                        v=int(r["payouts"][b][s]);assert v>0
                        assert len(s.split("-"))==BETS[b]
                        ww.append((rid,b,s,v,band(v)))
                counts[category]+=1;stats[category+"_ties"]+=int(r["dead_heat_top3"])
                if category=="normal":
                    support[k]+=1;monthly[d[:7]][k]+=1
                if len(rr)>=3000:
                    db.executemany("INSERT INTO races VALUES (?,?,?,?,?,?,?,?,?,?)",rr);db.executemany("INSERT INTO labels VALUES (?,?)",ll);db.executemany("INSERT INTO winners VALUES (?,?,?,?,?)",ww);db.commit();rr=[];ll=[];ww=[]
        db.executemany("INSERT INTO races VALUES (?,?,?,?,?,?,?,?,?,?)",rr);db.executemany("INSERT INTO labels VALUES (?,?)",ll);db.executemany("INSERT INTO winners VALUES (?,?,?,?,?)",ww);db.commit()
        print("INGEST",category,counts[category],flush=True)
    audit=json.loads((source/"audit.json").read_text())
    assert counts["normal"]==audit["counts"]["normal_total"] and counts["contest"]==audit["counts"]["contest_total"]
    # Normal exact grouping disregards only the order of whole separate lines.
    # Contest keys preserve raw published token structure and remain separate.
    db.executescript("""
    CREATE INDEX race_key ON races(category,composition,race_date);
    CREATE INDEX race_year ON races(year,field_size);
    CREATE TABLE composition_counts AS SELECT category,composition,field_size,COUNT(*) AS races,SUM(dead_heat) AS dead_heats,MIN(race_date) AS first_date,MAX(race_date) AS last_date FROM races GROUP BY category,composition,field_size;
    CREATE INDEX comp_counts_key ON composition_counts(category,composition);
    CREATE TABLE denominators AS SELECT r.category,r.composition,l.bet,COUNT(*) AS races FROM races r JOIN labels l USING(race_id) GROUP BY r.category,r.composition,l.bet;
    CREATE UNIQUE INDEX den_key ON denominators(category,composition,bet);
    CREATE TABLE outcome_counts AS SELECT r.category,r.composition,w.bet,w.selection,COUNT(*) AS hits,SUM(w.payout_yen) AS total_payout_yen,MIN(w.payout_yen) AS min_payout_yen,MAX(w.payout_yen) AS max_payout_yen FROM races r JOIN winners w USING(race_id) GROUP BY r.category,r.composition,w.bet,w.selection;
    CREATE INDEX outcome_key ON outcome_counts(category,composition,bet);
    CREATE VIEW outcome_statistics AS SELECT o.*,d.races AS denominator,CAST(o.hits AS REAL)/d.races AS hit_rate,CAST(o.total_payout_yen AS REAL)/o.hits AS mean_winning_payout_yen FROM outcome_counts o JOIN denominators d USING(category,composition,bet);
    CREATE TABLE yearly_denominators AS SELECT r.category,r.composition,r.year,l.bet,COUNT(*) AS races FROM races r JOIN labels l USING(race_id) GROUP BY r.category,r.composition,r.year,l.bet;
    CREATE UNIQUE INDEX yden_key ON yearly_denominators(category,composition,year,bet);
    CREATE TABLE yearly_outcomes AS SELECT r.category,r.composition,r.year,w.bet,w.selection,COUNT(*) AS hits,SUM(w.payout_yen) AS total_payout_yen FROM races r JOIN winners w USING(race_id) GROUP BY r.category,r.composition,r.year,w.bet,w.selection;
    CREATE INDEX yout_key ON yearly_outcomes(category,composition,year,bet);
    CREATE VIEW yearly_statistics AS SELECT o.*,d.races AS denominator,CAST(o.hits AS REAL)/d.races AS hit_rate FROM yearly_outcomes o JOIN yearly_denominators d USING(category,composition,year,bet);
    CREATE TABLE payout_distribution AS SELECT r.category,r.composition,w.bet,w.payout_band,COUNT(*) AS winning_rows,COUNT(DISTINCT w.race_id) AS races_with_payout,SUM(w.payout_yen) AS total_payout_yen FROM races r JOIN winners w USING(race_id) GROUP BY r.category,r.composition,w.bet,w.payout_band;
    CREATE INDEX payout_key ON payout_distribution(category,composition,bet);
    CREATE TABLE selection_payout_distribution AS SELECT r.category,r.composition,w.bet,w.selection,w.payout_band,COUNT(*) AS hits,SUM(w.payout_yen) AS total_payout_yen FROM races r JOIN winners w USING(race_id) GROUP BY r.category,r.composition,w.bet,w.selection,w.payout_band;
    CREATE INDEX sel_payout_key ON selection_payout_distribution(category,composition,bet,selection);
    """)
    # Zero-hit combinations are implicit: if denominator exists but no outcome row, hits=0.
    # All winners retained; tied outcomes can cause sum of marginal hit rates >1.
    assert db.execute("SELECT COUNT(*) FROM outcome_statistics WHERE hits>denominator").fetchone()[0]==0
    assert db.execute("SELECT SUM(hits) FROM outcome_counts").fetchone()[0]==db.execute("SELECT COUNT(*) FROM winners").fetchone()[0]
    hist=collections.Counter();prior=collections.defaultdict(collections.Counter)
    for m,mc in sorted(monthly.items()):
        for k,n in mc.items():
            v=hist[k];g="0" if v==0 else "1-4" if v<5 else "5-19" if v<20 else "20-49" if v<50 else "50+"
            prior[m[:4]][g]+=n
        hist.update(mc)
    summary={"source_run":48209865300,"counts":dict(counts),"ties":dict(stats),"normal_unique_compositions":len(support),"support":[{"min_examples":n,"compositions":sum(v>=n for v in support.values()),"races":sum(v for v in support.values() if v>=n)} for n in (1,2,5,10,20,50,100)],"past_month_support_by_year":dict(prior),"by_field":[dict(zip(("field_size","compositions","races"),r)) for r in db.execute("SELECT field_size,COUNT(*),SUM(races) FROM composition_counts WHERE category='normal' GROUP BY field_size ORDER BY field_size")],"top_compositions":support.most_common(20),"coverage_limitations":{"excluded_unresolved":audit["counts"]["unresolved"],"missing_source_days_not_recollected":True,"2012_2014_excluded":True,"no_full_odds_collected":True},"table_rows":{t:db.execute("SELECT COUNT(*) FROM "+t).fetchone()[0] for t in ("races","labels","winners","composition_counts","denominators","outcome_counts","yearly_outcomes","payout_distribution","selection_payout_distribution")}}
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    db.commit();assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok";db.close()
    print("SUMMARY",json.dumps(summary,ensure_ascii=False),flush=True)
if __name__=="__main__":main()
