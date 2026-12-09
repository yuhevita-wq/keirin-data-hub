#!/usr/bin/env python3
"""V2 archive repair. Exclude every pre-start withdrawal, retain actual dead-heat payouts,
keep contest lines separate. Never reconstruct a line from results. Preserve original archive.
"""
import argparse,gzip,json,re,sys,time,itertools
from collections import Counter,defaultdict
from pathlib import Path
from urllib.parse import urlsplit,urlunsplit
from bs4 import BeautifulSoup
from collect_loto_15y import Client,canonical,parse_line,parse_payout,compact,norm,save_json,save_gzip,dayid

def absent(v):return compact(v) in {"欠","欠車","欠場","欠乗","出走取消","取消"}
def rank(v):
    m=re.fullmatch(r"(\d+)(?:着)?",compact(v))
    return int(m[1]) if m else None
def detail_rows(soup):
    for t in soup.find_all("table"):
        rows=t.find_all("tr")
        for i,tr in enumerate(rows):
            h=[compact(c.get_text()) for c in tr.find_all(["th","td"],recursive=False)]
            if not {"着順","車番","選手名"}.issubset(h):continue
            ri,ci=h.index("着順"),h.index("車番");out={}
            for r in rows[i+1:]:
                c=[compact(x.get_text()) for x in r.find_all(["th","td"],recursive=False)]
                if len(c)<=max(ri,ci) or not re.fullmatch("[1-9]",c[ci]):continue
                car=int(c[ci])
                if car in out:raise ValueError("duplicate detailed result car")
                out[car]=c[ri]
            if out:return out
    raise ValueError("detailed result table not found")
def podium_orders(results):
    groups=defaultdict(list)
    for car,status in results.items():
        n=rank(status)
        if n is not None:groups[n].append(car)
    count=0;orders=[()]
    for n,g in sorted(groups.items()):
        if count>=3:break
        if n!=count+1:raise ValueError("inconsistent official rank sequence")
        take=min(len(g),3-count)
        orders=[a+b for a in orders for b in itertools.permutations(g,take)]
        count+=len(g)
    if count<3:raise ValueError("fewer than three verified finishers")
    return orders
def line_node(soup):
    for dl in soup.select("dl.racecard_footer-contents"):
        dt=dl.find("dt",recursive=False)
        if dt and compact(dt.get_text())=="並び予想":
            return dl.select_one("div.line_position")
    return None
def contest_line(node):
    if node is None:raise ValueError("contest forecast missing")
    tokens=[];cars=[];depth=0;contest=False
    for icon in node.find_all("span",class_="icon_p",recursive=False):
        cl=set(icon.get("class",[]));t=compact(icon.get_text())
        if "space" in cl:
            if depth:raise ValueError("separator inside contest")
            if tokens and tokens[-1]!="/":tokens.append("/")
        elif "bracket_open" in cl:
            if depth:raise ValueError("nested contest")
            depth=1;contest=True;tokens.append("(")
        elif "bracket_close" in cl:
            if not depth:raise ValueError("unbalanced contest")
            depth=0;tokens.append(")")
        elif "bullet" in cl:
            if not depth:raise ValueError("bullet outside contest")
            tokens.append("・")
        else:
            ds=[int(compact(x.get_text())) for x in icon.find_all("span",recursive=False) if re.fullmatch("[1-9]",compact(x.get_text()))]
            if not ds and t in ("","←","→"):continue
            if len(ds)!=1:raise ValueError("unverified contest car")
            cars.extend(ds);tokens.append(str(ds[0]))
    if depth or not contest or len(cars)!=len(set(cars)) or not cars:raise ValueError("invalid contest structure")
    return "".join(tokens).rstrip("/"),set(cars),tokens
def labels_from_payout(r,orders,carset):
    # Actual published selections are authoritative; validate against full official rank groups.
    expect={"trifecta":{"-".join(map(str,x)) for x in orders},
            "trio":{"-".join(map(str,sorted(x))) for x in orders},
            "exacta":{"-".join(map(str,x[:2])) for x in orders},
            "quinella":{"-".join(map(str,sorted(x[:2]))) for x in orders},
            "wide":{"-".join(map(str,sorted(pair))) for x in orders for pair in itertools.combinations(x,2)}}
    paid=r.get("payouts",{})
    for b in ("trifecta","trio"):
        if not paid.get(b) or set(paid[b])!=expect[b]:raise ValueError("official payout/rank disagreement: "+b)
    labels={}
    for b,p in paid.items():
        if not p:continue
        if b in expect:
            if set(p)!=expect[b]:continue # retain original payout data, do not mark an unverified label as usable
            if any(not set(map(int,k.split("-")))<=carset for k in p):raise ValueError("payout car outside forecast")
        labels[b]=sorted(p)
    return labels
def normal_offline(r):
    if not r.get("composition") or not r.get("podium"):return False
    if r["line_status"]!="published" or r["payout_status"]!="parsed":return False
    carset=set(map(int,r["composition"].replace("/","")))
    if carset!=set(r.get("result_cars",[])):return False
    # Normal accepted race: full results car set agrees, no pre-race absence header.
    h=r.get("result_headers",[])
    if any(absent(v) for v in h):return False
    p=tuple(map(int,r["podium"].split("-")))
    r["winning_selections"]=labels_from_payout(r,[p],carset)
    r["field_size"]=len(carset);r["dead_heat_top3"]=False
    r["official_podium_orders"]=[r["podium"]]
    r["repair_status"]="normal_verified_archive"
    return True
def repair(r,client):
    r=dict(r)
    r["original_composition"]=r.get("composition")
    r["winning_selections"]={};r["competition_composition"]=None
    r["usable_normal"]=False;r["usable_contest"]=False;r["dead_heat_top3"]=False
    r["absence_cars"]=[];r["repair_status"]="unclassified"
    if r.get("girls_by_label"):r["repair_status"]="excluded_girls";return r
    if any(absent(v) for v in r.get("result_headers",[])):
        r["repair_status"]="excluded_prestart_absence";return r
    if r["line_status"] in ("no_published_icons","no_published_cars"):
        r["repair_status"]="excluded_no_published_line";return r
    if r["line_status"]=="not_published_or_missing_container" and r["result_status"]=="no order table" and not r.get("payouts"):
        r["repair_status"]="excluded_missing_line_or_result";return r
    try:
        if normal_offline(r):
            r["usable_normal"]=True;return r
    except ValueError:pass
    rid=r["race_id"];u=urlsplit(r["source_url"])
    slug=u.path.strip("/").split("/")[0]
    path=f"/{slug}/racedetail/{rid}/"
    detail=urlunsplit(("https",u.hostname,path,"pageType=KS_RACE_CARD_PAGE_TYPE_SHOW_RESULT",""))
    html=client.get(detail);s=BeautifulSoup(html,"lxml")
    results=detail_rows(s);r["official_rank_by_car"]=results
    r["absence_cars"]=sorted(c for c,v in results.items() if absent(v))
    if r["absence_cars"]:
        r["repair_status"]="excluded_prestart_absence";return r
    if any(not compact(v) for v in results.values()):
        raise ValueError("unverified blank official rank")
    orders=podium_orders(results)
    node=line_node(s)
    # Never use observed racing order. If result-detail tab omits forecast, obtain card tab.
    if node is None:
        card=BeautifulSoup(client.get(urlunsplit(("https",u.hostname,path,"",""))),"lxml")
        node=line_node(card)
    if node is not None and node.select_one("span.icon_p.bracket_open"):
        key,cars,tokens=contest_line(node)
        r["competition_composition"]=key;r["competition_tokens"]=tokens;r["composition"]=None
    else:
        key,cars,st=parse_line(node)
        if not key:raise ValueError("published forecast unavailable on detail")
        # Existing meeting forecast must agree with detail forecast; no invented positions.
        old=r.get("original_composition") or r.get("published_line_unverified")
        if old and old!=key:raise ValueError("meeting/detail forecast disagreement")
        r["composition"]=key
    if cars!=set(results):raise ValueError("forecast differs from full official result car set")
    # Full result table includes fallen/disqualified/abandoned riders; field size is the published forecast.
    paid,status,ps=parse_payout(s.select_one("table.refund_table"))
    if ps!="parsed":raise ValueError("detail payouts unavailable")
    for b,p in r.get("payouts",{}).items():
        if b in paid and p!=paid[b]:raise ValueError("meeting/detail payout disagreement: "+b)
    r["payouts"]=paid;r["payout_type_status"]=status;r["payout_status"]=ps
    r["winning_selections"]=labels_from_payout(r,orders,cars)
    r["field_size"]=len(cars);r["dead_heat_top3"]=len(orders)>1
    r["podium"]="-".join(map(str,orders[0])) if len(orders)==1 else None
    r["official_podium_orders"]=["-".join(map(str,x)) for x in orders]
    r["usable_contest"]=bool(r["competition_composition"])
    r["usable_normal"]=not r["usable_contest"]
    r["repair_status"]="contest_verified" if r["usable_contest"] else "normal_repaired"
    return r
def selftest():
    assert podium_orders({1:"1",2:"2",3:"3",4:"落",5:"失"})==[(1,2,3)]
    assert set(podium_orders({1:"1",2:"1",3:"3",4:"4"}))=={(1,2,3),(2,1,3)}
    assert set(podium_orders({1:"1",2:"2",3:"3",4:"3"}))=={(1,2,3),(1,2,4)}
    assert absent("欠") and not absent("落") and not absent("失")
    html='<div class="line_position"><span class="icon_p"><span>1</span></span><span class="icon_p bracket_open">(</span><span class="icon_p"><span>2</span><span>競り</span></span><span class="icon_p bullet">・</span><span class="icon_p"><span>3</span></span><span class="icon_p bracket_close">)</span><span class="icon_p space"></span><span class="icon_p"><span>4</span></span></div>'
    assert contest_line(BeautifulSoup(html,"lxml").div)[:2]==("1(2・3)/4",{1,2,3,4})
    print("SELFTEST_OK",flush=True)
def main():
    p=argparse.ArgumentParser();p.add_argument("--selftest",action="store_true");p.add_argument("--source");p.add_argument("--year",type=int);p.add_argument("--out");p.add_argument("--limit",type=int,default=0);a=p.parse_args()
    selftest()
    if a.selftest:return
    out=Path(a.out);out.mkdir(parents=True,exist_ok=True)
    client=Client(2);counts=Counter();errors=[];seen=set();t=time.monotonic()
    with gzip.open(a.source,"rt",encoding="utf-8") as src, gzip.open(out/"repaired.jsonl.gz","wt",encoding="utf-8") as dst:
        for line in src:
            r=json.loads(line)
            if int(r["race_date"][:4])!=a.year:continue
            rid=r["race_id"]
            if rid in seen:raise ValueError("duplicate source ID")
            seen.add(rid);counts["source"]+=1
            try:q=repair(r,client)
            except PermissionError:raise
            except Exception as e:
                q=dict(r,repair_status="unresolved",usable_normal=False,usable_contest=False,winning_selections={})
                errors.append({"race_id":rid,"status":r["line_status"],"error":str(e)})
                counts["error:"+str(e)[:100]]+=1
            counts[q["repair_status"]]+=1
            counts["dead_heat_included"]+=int(bool(q.get("dead_heat_top3") and (q.get("usable_normal") or q.get("usable_contest"))))
            counts["normal_total"]+=int(bool(q.get("usable_normal")))
            counts["contest_total"]+=int(bool(q.get("usable_contest")))
            dst.write(json.dumps(q,ensure_ascii=False,separators=(",",":"))+"\n")
            if counts["source"]%1000==0:print("PROGRESS",a.year,dict(counts),flush=True)
            if a.limit and counts["source"]>=a.limit:break
    report={"year":a.year,"counts":dict(counts),"requests":client.requests,"elapsed_seconds":round(time.monotonic()-t,1),"errors":errors}
    save_json(out/"audit.json",report);print("AUDIT",json.dumps({k:v for k,v in report.items() if k!="errors"},ensure_ascii=False),flush=True)
    assert counts["source"]>0
if __name__=="__main__":main()
