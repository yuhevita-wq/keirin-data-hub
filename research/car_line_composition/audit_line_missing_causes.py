#!/usr/bin/env python3
"""Stratified DOM audit of historical missing lines. No modification of archive."""
import gzip,json,sys,re,random
from collections import defaultdict,Counter
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from bs4 import BeautifulSoup
from collect_loto_15y import Client,parse_line,compact,RACE
def main():
    src=Path(sys.argv[1]);out=Path("missing-line-audit");out.mkdir(exist_ok=True)
    groups=defaultdict(list)
    with gzip.open(src,"rt",encoding="utf-8") as f:
        for l in f:
            r=json.loads(l)
            if r["race_date"]<"2015" or r["composition"]:continue
            key=r["line_status"]
            if key=="line_result_car_set_mismatch":
                key+=":"+("no_podium" if not r["podium"] else "gap" if any(str(i) not in r["result_headers"] for i in range(4,max([int(x) for x in r["result_headers"] if x.isdigit()]+[3])+1)) else "no_gap")
            groups[key].append(r)
    rng=random.Random(37);client=Client(2);cache={};records=[]
    for key,items in sorted(groups.items()):
        # Six per major stratum; sample independently of outcomes. Older missing icons stratify by month.
        samples=rng.sample(items,min(6,len(items)))
        for r in samples:
            u=r["source_url"];rid=r["race_id"]
            try:
                if u not in cache:cache[u]=client.get(u)
                soup=BeautifulSoup(cache[u],"lxml")
                header=next(p for p in soup.select("p.race") if any(rid in a.get("href","") for a in p.find_all("a",href=True)))
                detail=urljoin(u,next(a["href"] for a in header.find_all("a",href=True) if rid in a["href"]))
                node=None;section=[]
                for el in header.next_elements:
                    if getattr(el,"name",None)=="p" and "race" in el.get("class",[]):break
                    if getattr(el,"name",None)=="div" and "line_position" in el.get("class",[]) and node is None:node=el
                    if isinstance(el,str):section.append(compact(el))
                # Save precise snippets, not rider names or entire source pages.
                def describe(n):
                    if n is None:return None
                    return {"text":compact(n.get_text(" ",strip=True))[:500],"html":str(n)[:12000],"icons":[{"class":i.get("class",[]),"text":compact(i.get_text()),"children":[{"class":j.get("class",[]),"text":compact(j.get_text())} for j in i.find_all("span",recursive=False)]} for i in n.find_all("span",class_="icon_p",recursive=False)]}
                ds=BeautifulSoup(client.get(detail),"lxml")
                candidates=[]
                for dl in ds.select("dl.racecard_footer-contents"):
                    dt=dl.find("dt",recursive=False)
                    if dt and compact(dt.get_text())=="並び予想":candidates.append(dl)
                detail_line=candidates[0] if candidates else None
                result_detail=urlsplit(detail)._replace(query="pageType=KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT").geturl()
                rs=BeautifulSoup(client.get(result_detail),"lxml")
                finish=[]
                for table in rs.find_all("table"):
                    txt=compact(table.get_text(" ",strip=True))
                    if all(w in txt for w in ("着順","車番","選手名","着差","上り")):
                        for tr in table.find_all("tr"):
                            cells=[compact(c.get_text(" ",strip=True)) for c in tr.find_all(["th","td"],recursive=False)]
                            if cells:finish.append(cells[:3])
                        break
                obj={"race_id":rid,"date":r["race_date"],"stratum":key,"meeting_url":u,"detail_url":detail,"original_status":r["line_status"],"result_headers":r.get("result_headers"),"result_cars":r.get("result_cars"),"published_line_unverified":r.get("published_line_unverified"),"meeting_line":describe(node),"detail_line":describe(detail_line),"result_detail_first_columns":finish,"explicit_markers":[w for w in ("競り","競合","欠車","欠場","欠乗","中止","落車","失格","棄権","並び予想がありません") if any(w in t for t in section)]}
            except PermissionError:raise
            except Exception as e:obj={"race_id":rid,"stratum":key,"error":str(e)}
            records.append(obj)
            print("CASE",json.dumps(obj,ensure_ascii=False),flush=True)
            (out/"cases.json").write_text(json.dumps(records,ensure_ascii=False,indent=2))
    print("AUDIT",json.dumps({"strata":{k:len(v) for k,v in groups.items()},"samples":len(records),"errors":sum("error" in r for r in records)},ensure_ascii=False),flush=True)
if __name__=="__main__":main()
