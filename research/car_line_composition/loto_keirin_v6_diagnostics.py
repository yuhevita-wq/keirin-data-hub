#!/usr/bin/env python3
"""Loto Keirin v6: diagnostic ablations, not an optimized betting strategy.
All evaluation is chronological by month, with final odds only.
"""
import csv,gzip,json,sys,math,hashlib
from collections import defaultdict,Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from final_odds_audit import loadyear,labels,BETS,REF

FINE=np.array([1,2,3,5,7,10,15,20,30,50,75,100,150,200,300,500,750,1000,2000,5000,np.inf])
COARSE=np.array([1,5,10,20,30,50,100,200,500,1000,np.inf])
SUP=np.array([0,1,5,20,50,np.inf])
PRICE=np.array([1,5,10,20,50,100,200,500,1000,5000,np.inf])
EV=np.array([0,.5,.8,1,2,5,10,20,40,100,np.inf])
class History:
    # exposure count, wins, sum of normalized market probabilities
    def __init__(self,edges,half=None):
        self.edges=edges;self.B=len(edges)-1;self.half=half
        self.data={};self.n=Counter()
    def weight(self,t):return 1.0 if self.half is None else 2**(t/self.half)
    def get(self,k,L,t):
        a=self.data.get(k)
        if a is None:return np.zeros((3,L,self.B),dtype=np.float64)
        return a.astype(np.float64)/self.weight(t)
    def update(self,k,L,bi,q,w,t):
        a=self.data.get(k)
        if a is None:
            a=np.zeros((3,L,self.B),dtype=np.float32);self.data[k]=a
        i=np.arange(L);v=self.weight(t)
        a[0,i,bi]+=v;a[1,w,bi[w]]+=v;a[2,i,bi]+=q*v
        self.n[k]+=1
def norm(p):
    p=np.maximum(p,1e-12);return p/p.sum()
def offset(q,h,e,k):return q*(h+k)/(e+k)
def rawv4(q,en,hn,g,bi,a):
    gp=(g[1,bi]+20*q)/(g[0,bi]+20)
    return (hn+a*gp)/(en+a)
def getdiag(a,bi):
    return a[:,np.arange(len(bi)),bi]
def rnd(rid,seed):
    return int.from_bytes(hashlib.blake2b((str(seed)+rid).encode(),digest_size=8).digest(),"big")/2**64
def selftest():
    h=History(FINE);q=np.array([.2,.3,.5]);b=np.array([0,1,2])
    h.update("x",3,b,q,2,1)
    z=getdiag(h.get("x",3,2),b)
    assert np.allclose(z[0],1) and np.allclose(z[1],[0,0,1]) and np.allclose(z[2],q)
    assert np.allclose(norm(offset(q,np.zeros(3),np.zeros(3),2)),q)
    d=History(FINE,6);d.update("x",3,b,q,2,0)
    assert np.allclose(getdiag(d.get("x",3,6),b)[0],.5)
    assert rnd("x",7)==rnd("x",7)
def main():
    selftest()
    src,b,mode=sys.argv[1:4]
    out=Path("diagnostic-results")/b/mode;out.mkdir(parents=True,exist_ok=True)
    audit=Counter();rows=defaultdict(list)
    with gzip.open(src,"rt",encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["truth"]=json.loads(r["winning_selections_json"]).get(b,[])
            r["paid"]=json.loads(r["payouts_json"]).get(b,{})
            rows[r["race_date"][:7]].append(r)
    with ThreadPoolExecutor(max_workers=6) as pool:files=list(pool.map(loadyear,range(2021,2027)))
    byyear={p.name.split("_")[1].split(".")[0]:p for p in files}
    hs={"full":History(FINE)}
    if mode.startswith("volume"):hs.update({"quarter":History(FINE),"half":History(FINE)})
    if mode=="method":hs["coarse"]=History(COARSE)
    if mode=="drift":hs.update({str(k):History(FINE,k) for k in (6,12,24)})
    glob={tag:defaultdict(lambda edges=edges:np.zeros((3,len(edges)-1),dtype=np.float64)) for tag,edges in (("fine",FINE),("coarse",COARSE))}
    assert glob["fine"][7].shape[1]==len(FINE)-1 and glob["coarse"][7].shape[1]==len(COARSE)-1
    score=defaultdict(lambda:np.zeros(8));cal=defaultdict(lambda:np.zeros((10,6)))
    coverage=defaultdict(lambda:np.zeros((5,4)));masses=defaultdict(lambda:np.zeros(4))
    cache={};seed=37 if mode=="volume_a" else 101
    def evaluate(p,name,cohort,month,o,q,win,pay,en,raw):
        p=norm(p);L=len(p);target=np.zeros(L);target[win]=1
        loss=-math.log(p[win]);marketloss=-math.log(q[win])
        a=score[month,cohort,name]
        a+=np.array([1,loss,float(np.dot(p,p)-2*p[win]+1),loss-marketloss,p[win],p[win]-q[win],(loss-marketloss)**2,float(np.sum((p-target)**2-(q-target)**2))])
        if cohort!="all":return
        if raw is not None:
            m=masses[month,name];m+=np.array([1,raw.sum(),raw[win],int(raw.sum()>1)])
        for tag,edges,vals in (("odds",PRICE,o),("support",SUP,en),("estimated_return",EV,p*o)):
            bi=np.searchsorted(edges,vals,side="right")-1;N=len(edges)-1
            c=cal[month,name,tag]
            c[:N,0]+=np.bincount(bi,minlength=N)
            c[bi[win],1]+=1
            c[:N,2]+=np.bincount(bi,weights=p,minlength=N)
            c[:N,3]+=np.bincount(bi,weights=q,minlength=N)
            c[bi[win],4]+=pay
            c[:N,5]+=np.bincount(bi,weights=p*o,minlength=N)
    for year in sorted({m[:4] for m in rows}):
        months=sorted(m for m in rows if m.startswith(year))
        ids={r["race_id"] for m in months for r in rows[m]}
        books={}
        with gzip.open(byyear[year],"rt",encoding="utf-8") as f:
            for line in f:
                d=json.loads(line)
                if d["race_id"] in ids:books[d["race_id"]]=d["odds"].get(BETS[b],{})
        audit["matched_"+year]=len(books)
        for month in months:
            t=(int(month[:4])-2021)*12+int(month[5:])-1
            pending=[]
            for r in rows[month]:
                rid=r["race_id"];k=r["composition"];cars="".join(sorted(k.replace("/","")));g=len(cars)
                if rid not in books:continue
                truth=r["truth"]
                if len(truth)!=1 or truth[0] not in r["paid"]:audit["missing_or_tied"]+=1;continue
                if cars not in cache:
                    legal=labels(cars,b);cache[cars]=(legal,{x:i for i,x in enumerate(legal)})
                legal,lookup=cache[cars];L=len(legal)
                book={s.replace("=","-"):v for s,v in books[rid].items()}
                if set(book)!=set(legal) or truth[0] not in lookup:audit["market_mismatch"]+=1;continue
                o=np.array([book[s] for s in legal])
                if not np.isfinite(o).all() or (o<1).any():audit["invalid_odds"]+=1;continue
                win=lookup[truth[0]];pay=r["paid"][truth[0]]/100
                if abs(pay-o[win])>.11:audit["payout_mismatch"]+=1;continue
                q=1/o;q/=q.sum()
                bi=np.searchsorted(FINE,o,side="right")-1
                bc=np.searchsorted(COARSE,o,side="right")-1
                pending.append((rid,k,g,L,bi,bc,q,win))
                audit["eligible"]+=1
                if hs["full"].n[k]<5:audit["warmup"]+=1;continue
                audit["evaluated"]+=1
                A=hs["full"].get(k,L,t);en,hn,ex=getdiag(A,bi);gf=glob["fine"][g]
                ss=np.searchsorted(SUP,en,side="right")-1
                c=coverage[month,"fine"]
                c[:,0]+=np.bincount(ss,minlength=5);c[ss[win],1]+=1
                c[:,2]+=np.bincount(ss,weights=q,minlength=5)
                c[:,3]+=np.bincount(ss,weights=ex,minlength=5)
                base=rawv4(q,en,hn,gf,bi,5)
                P={"market":(q,None),"v4_fine_s5":(base,base)}
                if mode.startswith("volume"):
                    for tag in ("quarter","half","full"):
                        e,h,x=getdiag(hs[tag].get(k,L,t),bi)
                        v=rawv4(q,e,h,gf,bi,5)
                        P["v4_"+tag]=(v,v)
                        v=offset(q,h,x,2)
                        P["offset_"+tag]=(v,v)
                elif mode=="method":
                    P["global_band_only"]=(offset(q,gf[1,bi],gf[2,bi],10),None)
                    for a in (5,20,100):
                        v=rawv4(q,en,hn,gf,bi,a);P["fine_s"+str(a)]=(v,v)
                        e,h,x=getdiag(hs["coarse"].get(k,L,t),bc)
                        v=rawv4(q,e,h,glob["coarse"][g],bc,a);P["coarse_s"+str(a)]=(v,v)
                    for a in (.5,2,10):
                        v=offset(q,hn,ex,a);P["offset_fine_"+str(a)]=(v,v)
                        v=offset(q,A[1].sum(axis=1),A[2].sum(axis=1),a);P["offset_no_bin_"+str(a)]=(v,v)
                        # Neighbor-bin pooling, with half weight to each adjacent interval.
                        z=getdiag(A,np.maximum(0,bi-1))*(bi>0)+getdiag(A,np.minimum(A.shape[2]-1,bi+1))*(bi<A.shape[2]-1)
                        v=offset(q,hn+.5*z[1],ex+.5*z[2],a)
                        P["offset_neighbors_"+str(a)]=(v,v)
                    v=norm(base)
                    for w in (.1,.25,.5):
                        P["blend_market_"+str(w)]=((1-w)*q+w*v,None)
                elif mode=="drift":
                    for tag in ("full","6","12","24"):
                        e,h,x=getdiag(hs[tag].get(k,L,t),bi)
                        v=rawv4(q,e,h,gf,bi,5);P["v4_decay_"+tag]=(v,v)
                        v=offset(q,h,x,2);P["offset_decay_"+tag]=(v,v)
                else:raise ValueError(mode)
                cohorts=["all"]
                if mode.startswith("volume") and hs["quarter"].n[k]>=5:cohorts.append("quarter_ge5")
                if hs["full"].n[k]>=50:cohorts.append("full_ge50")
                for name,(p,raw) in P.items():
                    for cohort in cohorts:evaluate(p,name,cohort,month,o,q,win,pay,en,raw)
            # Update strictly after all races in a month are scored.
            for rid,k,g,L,bi,bc,q,w in pending:
                hs["full"].update(k,L,bi,q,w,t)
                if mode.startswith("volume"):
                    u=rnd(rid,seed)
                    if u<.25:hs["quarter"].update(k,L,bi,q,w,t)
                    if u<.5:hs["half"].update(k,L,bi,q,w,t)
                elif mode=="method":hs["coarse"].update(k,L,bc,q,w,t)
                elif mode=="drift":
                    for tag in ("6","12","24"):hs[tag].update(k,L,bi,q,w,t)
                for tag,j in (("fine",bi),("coarse",bc)):
                    a=glob[tag][g];B=a.shape[1]
                    a[0]+=np.bincount(j,minlength=B);a[1,j[w]]+=1;a[2]+=np.bincount(j,weights=q,minlength=B)
            print("MONTH",b,mode,month,len(pending),flush=True)
        print("YEAR",year,"matched",len(books),flush=True)
        del books
    def save(name,header,rows):
        with (out/name).open("w",encoding="utf-8",newline="") as f:
            w=csv.writer(f);w.writerow(header);w.writerows(rows)
    aggregate=defaultdict(lambda:np.zeros(8))
    for (m,c,n),a in score.items():aggregate["all",c,n]+=a;aggregate[m[:4],c,n]+=a
    def scored(k,a):
        N=a[0];d=a[3]/N;sd=math.sqrt(max(0,a[6]/N-d*d))
        # IID SE only descriptive; monthly differences also saved for dependence-aware assessment.
        return (*k,int(N),a[1]/N,a[2]/N,d,sd/math.sqrt(N),a[4]/N,a[5]/N,a[7]/N)
    header=["period","cohort","model","races","logloss","brier","delta_logloss_vs_market","iid_se_descriptive","mean_probability_of_winner","delta_winner_probability","delta_brier_vs_market"]
    save("scores.csv",header,(scored(k,a) for k,a in sorted({**score,**aggregate}.items())))
    for k,a in sorted(aggregate.items()):
        if k[0]=="all" and k[1] in ("all","quarter_ge5"):print("DIAG_SCORE",b,mode,*scored(k,a),flush=True)
    edges={"odds":PRICE,"support":SUP,"estimated_return":EV}
    def calrows():
        for (m,n,tag),a in sorted(cal.items()):
            for i in range(len(edges[tag])-1):
                N,H,P,Q,R,E=a[i]
                if N:yield (m,n,tag,edges[tag][i],edges[tag][i+1],int(N),int(H),P,Q,R,E,H/N,P/N,Q/N,R/N,E/N)
    save("calibration.csv",["month","model","axis","lower","upper","candidates","hits","expected_hits","market_expected_hits","return_units","estimated_return_units","actual_hit_rate","predicted_hit_rate","market_hit_rate","realized_return","estimated_return"],calrows())
    save("cell_coverage.csv",["month","binning","lower","upper","candidates","hits","current_market_mass","past_market_mass"],((*k,SUP[i],SUP[i+1],*a[i]) for k,a in sorted(coverage.items()) for i in range(5)))
    save("normalization.csv",["month","model","races","sum_raw_probability_mass","sum_raw_winner_probability","races_raw_mass_gt1"],((*k,*a) for k,a in sorted(masses.items())))
    (out/"audit.json").write_text(json.dumps({"bet":b,"mode":mode,"source":REF,"audit":dict(audit),"seed":seed,"history_fractions":[.25,.5,1],"notes":"Monthly no-future training; equal evaluation cohorts; final odds only; conditional comparisons not causal proof"},indent=2))
    print("AUDIT",b,mode,json.dumps(dict(audit)),flush=True)
    if not score:raise RuntimeError("No evaluated races")
if __name__=="__main__":
    if len(sys.argv)==2 and sys.argv[1]=="--selftest":selftest();print("SELFTEST_OK")
    else:main()
