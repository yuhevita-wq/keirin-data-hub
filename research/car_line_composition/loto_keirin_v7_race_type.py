#!/usr/bin/env python3
"""Loto Keirin v7: measure incremental predictive information from class and race stage.
No rider features, track, or grade as predictors. Final prices only. Paired monthly validation.
"""
import csv,gzip,json,sys,math,re,unicodedata
from pathlib import Path
from collections import defaultdict,Counter
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from final_odds_audit import loadyear,labels,BETS,REF
from loto_keirin_v6_diagnostics import History,FINE,COARSE,norm,getdiag

def classify(value):
    s=unicodedata.normalize("NFKC",str(value or "")).replace(" ","")
    # Meeting grade is intentionally not a feature. Unknown classes stay unknown.
    if re.search(r"チャレンジ|A3級|A級3班|A3/|A級A3",s):c="A級チャレンジ"
    elif re.search(r"S級|S[12]班|S[12]/",s):c="S級"
    elif re.search(r"A級|A[12]班|A[12]/",s):c="A級"
    else:c="不明"
    if re.search(r"詳細不明|種別不明|UNKNOWN|REPAIR",s,re.I):return c,"不明"
    # More specific strings first; keep the finer distinctions for separate tests.
    for pattern,name in [
        (r"初日特選|初特選","初日特選"),
        (r"特別一般|特一般","特一般"),
        (r"準決勝|準決","準決勝"),
        (r"決勝","決勝"),
        (r"二次予選A|2次予選A","二次予選A"),
        (r"二次予選B|2次予選B","二次予選B"),
        (r"二次予選|2次予選","二次予選"),
        (r"一次予選|1次予選","一次予選"),
        (r"予選","予選"),
        (r"特別選抜|特選抜","特別選抜"),
        (r"選抜","選抜"),
        (r"特秀","特秀"),
        (r"優秀","優秀"),
        (r"特選","特選"),
        (r"一般","一般"),
        (r"新人戦","新人戦"),
    ]:
        if re.search(pattern,s):return c,name
    return c,"不明"
def family(stage):
    return "予選系" if "予選" in stage else stage
def check():
    cases={"F2/A級チャレンジ一般":("A級チャレンジ","一般"),"F1/S級準決勝":("S級","準決勝"),"F1/A級初日特選":("A級","初日特選"),"G3/S級二次予選B":("S級","二次予選B"),"A級特一般":("A級","特一般"),"S級/詳細不明":("S級","不明")}
    for s,v in cases.items():assert classify(s)==v,(s,classify(s))
    assert family("二次予選B")=="予選系"
    for edges in (FINE,COARSE):
        h=History(edges);q=np.array([.2,.3,.5]);bi=np.array([0,1,len(edges)-2]);h.update("x",3,bi,q,1,0)
        assert np.allclose(getdiag(h.get("x",3,0),bi)[1],[0,1,0])
def main():
    check()
    src,b,binname=sys.argv[1:4];edges=FINE if binname=="fine" else COARSE;B=len(edges)-1
    out=Path("stage-results")/b/binname;out.mkdir(parents=True,exist_ok=True)
    rows=defaultdict(list);audit=Counter();labels_audit=Counter()
    with gzip.open(src,"rt",encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["truth"]=json.loads(r["winning_selections_json"]).get(b,[])
            r["paid"]=json.loads(r["payouts_json"]).get(b,{})
            rows[r["race_date"][:7]].append(r)
    with ThreadPoolExecutor(max_workers=6) as pool:files=list(pool.map(loadyear,range(2021,2027)))
    byyear={p.name.split("_")[1].split(".")[0]:p for p in files}
    H={n:History(edges) for n in ("exact","class","family","stage")}
    G={n:defaultdict(lambda:np.zeros((3,B),dtype=np.float64)) for n in H}
    cache={};scores=defaultdict(lambda:np.zeros(5));cal=defaultdict(lambda:np.zeros((B,4)))
    supports=defaultdict(lambda:np.zeros((5,3)))
    thresholds=np.array([0,1,5,20,50,np.inf])
    def correction(a,k):return (a[1]+k)/(a[2]+k)
    def apply(q,a,k,parent=None):
        ratio=correction(a,k) if parent is None else (a[1]+k*parent)/(a[2]+k)
        return norm(q*ratio)
    def evaluate(m,c,s,n,p,q,o,win,pay,bi):
        p=norm(p);loss=-math.log(p[win]);base=-math.log(q[win])
        a=scores[m,c,s,n];a+=np.array([1,loss,float(np.dot(p,p)-2*p[win]+1),loss-base,(loss-base)**2])
        if s=="ALL":
            a=cal[m,n];a[:,0]+=np.bincount(bi,minlength=B);a[bi[win],1]+=1
            a[:,2]+=np.bincount(bi,weights=p,minlength=B);a[bi[win],3]+=pay
    for year in sorted({m[:4] for m in rows}):
        months=sorted(m for m in rows if m.startswith(year))
        ids={r["race_id"] for m in months for r in rows[m]}
        books={}
        with gzip.open(byyear[year],"rt",encoding="utf-8") as f:
            for line in f:
                d=json.loads(line)
                if d["race_id"] in ids:books[d["race_id"]]=(d.get("race_type",""),d["odds"].get(BETS[b],{}))
        audit["matched_"+year]=len(books)
        for m in months:
            pending=[]
            for r in rows[m]:
                rid=r["race_id"];comp=r["composition"];cars="".join(sorted(comp.replace("/","")));g=len(cars)
                if rid not in books:continue
                raw,book=books[rid];c,s=classify(raw);fa=family(s)
                labels_audit[year,raw,c,s]+=1
                truth=r["truth"]
                if len(truth)!=1 or truth[0] not in r["paid"]:audit["invalid_result"]+=1;continue
                if cars not in cache:
                    legal=labels(cars,b);cache[cars]=(legal,{x:i for i,x in enumerate(legal)})
                legal,lookup=cache[cars];L=len(legal)
                book={x.replace("=","-"):v for x,v in book.items()}
                if set(book)!=set(legal) or truth[0] not in lookup:audit["invalid_book"]+=1;continue
                o=np.array([book[x] for x in legal],float)
                if not np.isfinite(o).all() or (o<1).any():audit["invalid_odds"]+=1;continue
                win=lookup[truth[0]];pay=r["paid"][truth[0]]/100
                if abs(pay-o[win])>.11:audit["payout_mismatch"]+=1;continue
                q=1/o;q/=q.sum();bi=np.searchsorted(edges,o,side="right")-1
                keys={"exact":comp,"class":(comp,c),"family":(comp,c,fa),"stage":(comp,c,s)}
                groups={"exact":g,"class":(g,c),"family":(g,c,fa),"stage":(g,c,s)}
                active=["exact"]
                if c!="不明":active.append("class")
                if c!="不明" and s!="不明":active+=["family","stage"]
                pending.append((keys,groups,active,L,bi,q,win))
                audit["eligible"]+=1
                if len(active)!=4:audit["unknown_class_or_stage"]+=1;continue
                if H["exact"].n[comp]<5:audit["warmup"]+=1;continue
                audit["evaluated"]+=1
                A={n:getdiag(H[n].get(keys[n],L,0),bi) for n in active}
                GA={n:G[n][groups[n]][:,bi] for n in active}
                P={"market":q}
                for n in active:
                    v=A[n];glob=GA[n];gp=(glob[1]+20*q)/(glob[0]+20)
                    P[n+"_v4_s5"]=norm((v[1]+5*gp)/(v[0]+5))
                    # Keep class-only and stage-only comparisons on the exact same cohort.
                    P[n+"_global"]=apply(q,glob,10)
                    for a in (2,10):P[n+"_offset_"+str(a)]=apply(q,v,a)
                    idx=np.searchsorted(thresholds,v[0],side="right")-1
                    a=supports[m,c,s,n];a[:,0]+=np.bincount(idx,minlength=5);a[idx[win],1]+=1
                    a[:,2]+=np.bincount(idx,weights=q,minlength=5)
                for strength in (2,10):
                    # Partial pooling: same candidate market residual estimated at successive levels.
                    # Parent includes child history; shrinkage is predictive, not an independent prior.
                    ratio=correction(A["exact"],strength)
                    P["hier_exact_"+str(strength)]=norm(q*ratio)
                    for n in ("class","family","stage"):
                        ratio=(A[n][1]+strength*ratio)/(A[n][2]+strength)
                        P["hier_"+n+"_"+str(strength)]=norm(q*ratio)
                for n,p in P.items():
                    for cc,ss in (("ALL","ALL"),(c,"ALL"),(c,s)):
                        evaluate(m,cc,ss,n,p,q,o,win,pay,bi)
            for keys,groups,active,L,bi,q,win in pending:
                for n in active:
                    H[n].update(keys[n],L,bi,q,win,0)
                    a=G[n][groups[n]];a[0]+=np.bincount(bi,minlength=B);a[1,bi[win]]+=1;a[2]+=np.bincount(bi,weights=q,minlength=B)
            print("MONTH",b,binname,m,len(pending),flush=True)
        del books
    def save(name,header,rows):
        with (out/name).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f);w.writerow(header);w.writerows(rows)
    agg=defaultdict(lambda:np.zeros(5))
    for (m,c,s,n),a in scores.items():
        agg["ALL",c,s,n]+=a;agg[m[:4],c,s,n]+=a
    def score(k,a):
        N=a[0];d=a[3]/N
        return (*k,int(N),a[1]/N,a[2]/N,d,math.sqrt(max(0,a[4]/N-d*d)/N))
    save("scores.csv",["period","class","stage","model","races","logloss","brier","delta_logloss_market","iid_se_descriptive"],(score(k,a) for k,a in sorted({**scores,**agg}.items())))
    for k,a in sorted(agg.items()):
        if k[:3]==("ALL","ALL","ALL"):print("SCORE",b,binname,*score(k,a),flush=True)
    save("raw_labels.csv",["year","raw","class","stage","races"],((*k,v) for k,v in sorted(labels_audit.items())))
    save("support.csv",["month","class","stage","level","prior_count_lower","prior_count_upper","candidates","hits","market_expected_hits"],((*k,thresholds[i],thresholds[i+1],*a[i]) for k,a in sorted(supports.items()) for i in range(5)))
    save("calibration.csv",["month","model","odds_lower","odds_upper","candidates","wins","predicted_wins","actual_return_units"],((*k,edges[i],edges[i+1],*a[i]) for k,a in sorted(cal.items()) for i in range(B)))
    (out/"audit.json").write_text(json.dumps({"source":REF,"audit":dict(audit),"binning":binname,"class_parser":"explicit regex; unknown excluded from paired evaluation","limitations":"final odds; no prospective performance claim; class and stage observational associations"},ensure_ascii=False,indent=2))
    print("AUDIT",b,binname,json.dumps(dict(audit)),flush=True)
    if not scores:raise RuntimeError("No labeled paired evaluation races")
if __name__=="__main__":
    if sys.argv[1:]==["--selftest"]:check();print("SELFTEST_OK")
    else:main()
