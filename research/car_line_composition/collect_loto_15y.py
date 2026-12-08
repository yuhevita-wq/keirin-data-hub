#!/usr/bin/env python3
"""15-year historical collection. One daily index + one meeting result list.
No full odds requests. Store only published data, including explicitly missing lines.
No inferred line separators, no rider attributes, no result-derived forecasts.
"""
import argparse,csv,gzip,json,re,time,unicodedata,calendar,os
from collections import Counter
from datetime import date,timedelta
from pathlib import Path
from urllib.parse import urljoin,urlsplit,urlunsplit
from urllib.robotparser import RobotFileParser
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

BASE="https://keirin.kdreams.jp"
AGENT="keirin-line-archive-research"
INDEX=BASE+"/raceresult/{:%Y/%m/%d}/"
VENUE=re.compile(r"^/([a-z0-9_-]+)/raceresult/(\d{14})/?$")
RACE=re.compile(r"/racedetail/(\d{16})/")
TYPES=("frame_quinella","frame_exacta","quinella","exacta","trio","trifecta","wide")
def norm(x):return unicodedata.normalize("NFKC",str(x or "")).strip()
def compact(x):return re.sub(r"\s+","",norm(x))
def dayid(rid):
    if not re.fullmatch(r"\d{16}",rid):raise ValueError("invalid race ID")
    n=int(rid[10:12])
    if not 1<=n<=7 or not 1<=int(rid[12:])<=12:raise ValueError("invalid day/race number")
    return date(int(rid[2:6]),int(rid[6:8]),int(rid[8:10]))+timedelta(days=n-1)
def daily_meetings(html,day):
    found={}
    for a in BeautifulSoup(html,"lxml").find_all("a",href=True):
        u=urlsplit(urljoin(INDEX.format(day),a["href"]));m=VENUE.fullmatch(u.path)
        if u.hostname!="keirin.kdreams.jp" or not m or compact(a.get_text())!="一覧":continue
        mid=m[2]
        if mid[-2:]!="00" or dayid(mid[:12]+"0001")!=day:continue
        clean=urlunsplit(("https",u.hostname,u.path,"",""))
        if mid in found and found[mid]!=clean:raise ValueError("conflicting meeting URLs")
        found[mid]=clean
    if not found:raise ValueError("no verified daily meeting links")
    return found
def cells(tr):return tr.find_all(["th","td"],recursive=False)
def canonical(groups):
    if not groups or any(not g for g in groups):raise ValueError("empty line")
    cars=[i for g in groups for i in g]
    if any(not 1<=i<=9 for i in cars) or len(cars)!=len(set(cars)):raise ValueError("invalid/duplicate car")
    return "/".join("".join(map(str,g)) for g in sorted(tuple(g) for g in groups)),set(cars)
def parse_line(node):
    # The published separator is a span.icon_p.space; never infer one from rider styles.
    if node is None:return None,set(),"not_published_or_missing_container"
    icons=node.find_all("span",class_="icon_p",recursive=False)
    if not icons:return None,set(),"no_published_icons"
    groups=[];cur=[]
    for icon in icons:
        cl=set(icon.get("class",[]))
        if "space" in cl:
            if cur:groups.append(cur);cur=[]
            continue
        direct=icon.find_all("span",recursive=False)
        digits=[int(compact(s.get_text())) for s in direct if re.fullmatch("[1-9]",compact(s.get_text()))]
        if not digits:
            if compact(icon.get_text()) in ("","←","→"):continue
            raise ValueError("unrecognized line icon")
        if len(digits)!=1:raise ValueError("ambiguous line icon")
        cur.append(digits[0])
    if cur:groups.append(cur)
    if not groups:return None,set(),"no_published_cars"
    key,cars=canonical(groups)
    return key,cars,"published"
def parse_order(table):
    if table is None:raise ValueError("no order table")
    tr=table.find_all("tr")
    if len(tr)<2:raise ValueError("empty order table")
    hdr=[compact(c.get_text()) for c in cells(tr[0])]
    if hdr[:3]!=["1着","2着","3着"]:raise ValueError("unverified podium headers")
    vals=cells(tr[1]);cars=[]
    for cell in vals:
        v=norm(cell.get_text(" ",strip=True))
        if not v:continue
        m=re.match(r"^([1-9])(?:\D|$)",v)
        if not m:raise ValueError("unverified result car")
        cars.append(int(m[1]))
    if len(cars)<3 or len(set(cars))!=len(cars):raise ValueError("invalid result car set")
    return cars[:3],set(cars),hdr
def parse_payout(table):
    if table is None:return {},{},"missing_refund_table"
    rows=table.find_all("tr")
    if len(rows)<2:return {},{},"invalid_refund_rows"
    a=cells(rows[0]);b=cells(rows[1])
    if len(a)<11 or len(b)<6:return {},{},"unrecognized_refund_layout"
    specs=[("frame_quinella",a[2]),("frame_exacta",b[1]),("quinella",a[5]),("exacta",b[3]),("trio",a[8]),("trifecta",b[5]),("wide",a[10])]
    paid={};statuses={}
    for typ,node in specs:
        raw=norm(node.get_text(" ",strip=True))
        if "未発売" in compact(raw):statuses[typ]="not_offered";continue
        found={}
        for dl in node.find_all("dl"):
            dt=dl.find("dt");dd=dl.find("dd")
            if dt is None or dd is None:continue
            sel=compact(dt.get_text()).replace("−","-").replace("－","-")
            amt=re.search(r"([\d,]+)\s*円",norm(dd.get_text(" ",strip=True)))
            if amt is None:continue
            if not re.fullmatch(r"[1-9](?:[-=][1-9]){1,2}",sel):continue
            nums=re.split("[-=]",sel)
            if len(nums)!=(3 if typ in ("trio","trifecta") else 2):continue
            if typ in ("frame_quinella","quinella","trio","wide"):nums.sort()
            k="-".join(nums);v=int(amt[1].replace(",",""))
            if k in found and found[k]!=v:raise ValueError("conflicting payouts")
            if v>0:found[k]=v
        if found:paid[typ]=found;statuses[typ]="paid"
        else:statuses[typ]="refund_or_unparsed" if raw else "empty"
    return paid,statuses,"parsed"
def parse_meeting(html,url,day):
    mid=VENUE.fullmatch(urlsplit(url).path)[2]
    soup=BeautifulSoup(html,"lxml");seen=set();rows=[]
    for p in soup.select("p.race"):
        anchors=[a for a in p.find_all("a",href=True) if RACE.search(urlsplit(urljoin(url,a["href"])).path)]
        if not anchors:continue
        rid=RACE.search(urlsplit(urljoin(url,anchors[0]["href"])).path)[1]
        if rid[:12]!=mid[:12] or dayid(rid)!=day:raise ValueError("race does not belong to meeting/date")
        if rid in seen:raise ValueError("duplicate published race header")
        seen.add(rid)
        label=norm(anchors[0].get_text(" ",strip=True))
        typ=re.sub(r"^\s*\d+\s*R\s*","",label,flags=re.I).strip()
        girls=any(x in compact(typ).upper() for x in ("ガールズ","L級","GIRLS","女子"))
        order=refund=line=None
        for el in p.next_elements:
            name=getattr(el,"name",None)
            if name=="p" and "race" in el.get("class",[]):break
            if name=="table":
                cl=el.get("class",[])
                if "order_table" in cl and order is None:order=el
                if "refund_table" in cl and refund is None:refund=el
            if name=="div" and "line_position" in el.get("class",[]) and line is None:line=el
        row={"race_id":rid,"race_date":day.isoformat(),"venue_code":rid[:2],"race_no":int(rid[-4:]),"race_type_raw":typ,"girls_by_label":girls,"source_url":url,"line_status":"","result_status":"","payout_status":"","composition":None,"field_size":None,"podium":None,"payouts":{},"payout_type_status":{}}
        try:
            podium,cars,hdr=parse_order(order)
            row["podium"]="-".join(map(str,podium));row["field_size"]=len(cars);row["result_status"]="published_standard_podium"
            row["result_cars"]=sorted(cars)
            # Explicitly record withdrawals/disqualifications in source headers; do not infer missing starters.
            row["result_headers"]=hdr
        except ValueError as e:row["result_status"]=str(e);cars=set();podium=None
        try:
            key,lc,stat=parse_line(line)
            row["line_status"]=stat
            if key and cars and lc==cars:row["composition"]=key
            elif key:row["line_status"]="line_result_car_set_mismatch";row["published_line_unverified"]=key
        except ValueError as e:row["line_status"]=str(e)
        try:
            paid,status,ps=parse_payout(refund)
            row["payouts"]=paid;row["payout_type_status"]=status;row["payout_status"]=ps
            if podium:
                p3="-".join(map(str,podium));t3="-".join(map(str,sorted(podium)))
                # Do not use payout data that disagrees with independently parsed podium.
                for bet,sel in (("trifecta",p3),("trio",t3)):
                    if bet in paid and (len(paid[bet])!=1 or sel not in paid[bet]):
                        row["payout_status"]="nonstandard_or_conflicting_podium_payout"
        except ValueError as e:row["payout_status"]=str(e)
        row["usable_line_podium"]=bool(row["composition"] and row["podium"] and not girls and row["payout_status"]!="nonstandard_or_conflicting_podium_payout")
        row["usable_payout"]=bool(row["usable_line_podium"] and all(len(row["payouts"].get(b,{}))==1 for b in ("trio","trifecta")))
        rows.append(row)
    if not rows:raise ValueError("no race headers parsed")
    return rows
class Client:
    def __init__(self,pause):
        self.pause=max(2.,pause);self.last=0.;self.requests=0
        self.s=requests.Session();self.s.headers.update({"User-Agent":AGENT,"Accept-Language":"ja"})
        self.s.mount("https://",HTTPAdapter(max_retries=Retry(total=2,connect=2,read=2,status=0,backoff_factor=2)))
        self.robots=RobotFileParser();self.robots.set_url(BASE+"/robots.txt")
        r=self.s.get(BASE+"/robots.txt",timeout=30);self.last=time.monotonic();self.requests+=1
        if r.status_code==200:self.robots.parse(r.text.splitlines())
        elif r.status_code==404:self.robots.parse([])
        else:raise RuntimeError("robots access not verified: "+str(r.status_code))
        self.pause=max(self.pause,float(self.robots.crawl_delay(AGENT) or 0),float(self.robots.crawl_delay("*") or 0))
    def get(self,url):
        if not self.robots.can_fetch(AGENT,url):raise PermissionError("robots disallows "+url)
        time.sleep(max(0,self.pause-(time.monotonic()-self.last)))
        r=self.s.get(url,timeout=40);self.last=time.monotonic();self.requests+=1
        if r.status_code in (403,429):raise PermissionError("source access limited "+str(r.status_code))
        r.raise_for_status()
        if not r.encoding or r.encoding.lower()=="iso-8859-1":r.encoding=r.apparent_encoding
        return r.text
def save_gzip(p,rows):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(".tmp")
    with gzip.open(tmp,"wt",encoding="utf-8") as f:
        for r in sorted(rows,key=lambda r:r["race_id"]):f.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")
    tmp.replace(p)
def save_json(p,o):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps(o,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(p)
def collect(days,out,pause):
    out.mkdir(parents=True,exist_ok=True);client=Client(pause);total=Counter();start=time.monotonic()
    all_issues=[];daily=[]
    for day in days:
        output=out/(day.isoformat()+".jsonl.gz");ledger=out/(day.isoformat()+".json")
        if ledger.exists() and output.exists():
            old=json.loads(ledger.read_text())
            if old["fetch_complete"]:
                daily.append(old);total.update(old["counts"]);continue
        issues=[];rows={};meetings={}
        try:meetings=daily_meetings(client.get(INDEX.format(day)),day)
        except PermissionError:raise
        except Exception as exc:issues.append({"stage":"index","error":str(exc)})
        for mid,url in sorted(meetings.items()):
            try:
                for r in parse_meeting(client.get(url),url,day):
                    if r["race_id"] in rows:raise ValueError("duplicate daily race")
                    rows[r["race_id"]]=r
            except PermissionError:raise
            except Exception as exc:issues.append({"stage":"meeting","url":url,"error":str(exc)})
        counts=Counter(races=len(rows),meetings=len(meetings),days=1)
        for r in rows.values():
            counts["line_published_valid"]+=int(bool(r["composition"]))
            counts["standard_podium"]+=int(bool(r["podium"]))
            counts["usable_line_podium"]+=int(r["usable_line_podium"])
            counts["usable_payout"]+=int(r["usable_payout"])
            counts["girls_by_label"]+=int(r["girls_by_label"])
            counts["line_status:"+r["line_status"]]+=1
            counts["payout_status:"+r["payout_status"]]+=1
        rec={"day":day.isoformat(),"fetch_complete":bool(meetings) and not issues,"counts":dict(counts),"issues":issues}
        save_gzip(output,rows.values());save_json(ledger,rec)
        daily.append(rec);total.update(counts);all_issues.extend(issues)
        print("DAY",json.dumps(rec,ensure_ascii=False),flush=True)
        if len(daily)>=3 and all(not x["fetch_complete"] and x["counts"]["races"]==0 for x in daily[-3:]):
            raise RuntimeError("three consecutive days without verifiable pages; stop instead of treating as complete")
    manifest={"counts":dict(total),"days_requested":len(days),"days_fetched_complete":sum(x["fetch_complete"] for x in daily),"issues":all_issues,"requests":client.requests,"elapsed_seconds":round(time.monotonic()-start,1)}
    save_json(out/"manifest.json",manifest);print("MANIFEST",json.dumps(manifest,ensure_ascii=False),flush=True)
    return manifest
def selftest():
    html='<p class="race"><a href="/x/racedetail/2720181228010001/">1R S級準決勝</a></p><table class="order_table"><tr><th>1着</th><th>2着</th><th>3着</th></tr><tr><td>2選手</td><td>1選手</td><td>3選手</td></tr></table><div class="line_position"><span class="icon_p"><span>2</span><span>逃げ</span></span><span class="icon_p"><span>1</span></span><span class="icon_p space"></span><span class="icon_p"><span>3</span></span></div>'
    r=parse_meeting(html,BASE+"/x/raceresult/27201812280100/",date(2018,12,28))[0]
    assert r["composition"]=="21/3" and r["podium"]=="2-1-3" and r["usable_line_podium"]
    assert canonical([[3],[2,1]])[0]=="21/3"
    assert canonical([[1,2],[3]])[0]!="21/3"
    assert parse_line(None)[0] is None
    assert dayid("2720181228030001")==date(2018,12,30)
    print("SELFTEST_OK",flush=True)
def main():
    p=argparse.ArgumentParser();p.add_argument("--selftest",action="store_true");p.add_argument("--pilot",action="store_true");p.add_argument("--month");p.add_argument("--out",required=False,default="archive");p.add_argument("--pause",type=float,default=2.0);args=p.parse_args()
    selftest()
    if args.selftest:return
    if args.pilot:
        # One published winter and one summer date per year. Pilot is an audit, not a complete census.
        days=[date(y,m,d) for y in range(2012,2027) for m,d in ((1,15),(7,15))]
        manifest=collect(days,Path(args.out),args.pause)
        ledgers=[json.loads((Path(args.out)/(d.isoformat()+".json")).read_text()) for d in days]
        peryear={str(y):dict(Counter()) for y in range(2012,2027)}
        for y in peryear:
            c=Counter()
            for a in ledgers:
                if a["day"].startswith(y):c.update(a["counts"])
            peryear[y]=dict(c)
        save_json(Path(args.out)/"pilot_years.json",peryear)
        print("PILOT_YEARS",json.dumps(peryear,ensure_ascii=False),flush=True)
        recent=[a for a in ledgers if int(a["day"][:4])>=2023]
        n=sum(a["counts"].get("races",0) for a in recent)
        good=sum(a["counts"].get("usable_line_podium",0) for a in recent)
        payout=sum(a["counts"].get("usable_payout",0) for a in recent)
        # Gate verifies parsing on modern pages before launching the much larger collection.
        if n<100 or good/n<.6 or payout/max(1,good)<.8:raise RuntimeError(f"pilot not sufficient: recent races={n}, valid={good}, payout={payout}")
    else:
        y,m=map(int,args.month.split("-"));end=date(y,m,calendar.monthrange(y,m)[1])
        end=min(end,date(2026,12,7))
        start=date(y,m,1);days=[start+timedelta(days=i) for i in range((end-start).days+1)]
        if not days:raise ValueError("empty month")
        r=collect(days,Path(args.out),args.pause)
        if r["days_fetched_complete"]!=len(days):raise RuntimeError("month incomplete; partial records retained")
if __name__=="__main__":main()
