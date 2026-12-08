#!/usr/bin/env python3
"""V10 export: fixed V9 predictions, pre-result features and separate outcome labels."""
import csv,gzip,json,sys,math
from contextlib import ExitStack
from collections import defaultdict,Counter
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from final_odds_audit import loadyear,labels,BETS,REF
from loto_keirin_v8_payout_distribution import EDGES,B,typ,keys,prob
from loto_keirin_v6_diagnostics import History,FINE,getdiag,norm

LEVELS=("field","shape","class","stage","shape_stage")
PARENT={"shape":"field","class":"field","stage":"class","shape_stage":"shape"}
RULES=((1.0,np.inf),(20.,40.))
def project(p,bi,desired,w):
    """Change band mass, preserving the base relative probabilities within each band."""
    m=np.bincount(bi,weights=p,minlength=B)
    available=m>0
    d=np.where(available,desired,0.)
    if d.sum()<=0:return p.copy()
    d/=d.sum()
    target=(1-w)*m+w*d
    ratio=np.divide(target,m,out=np.zeros_like(m),where=available)
    return norm(p*ratio[bi])
def test():
    p=np.array([.2,.3,.5]);bi=np.array([0,0,1]);d=np.zeros(B);d[0]=.3;d[1]=.2;d[2]=.5
    z=project(p,bi,d,1.)
    assert np.allclose(z,[.24,.36,.4]) and np.isclose(z.sum(),1)
    assert np.allclose(project(p,bi,d,0.),p)
    assert np.allclose(project(p,bi,np.eye(B)[2],1.),p)
    assert np.isfinite(z).all()
def main():
    test()
    src,b=sys.argv[1:3];out=Path("v10-results")/b;out.mkdir(parents=True,exist_ok=True)
    rows=defaultdict(list);audit=Counter()
    with gzip.open(src,"rt",encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            r["truth"]=json.loads(r["winning_selections_json"]).get(b,[])
            r["paid"]=json.loads(r["payouts_json"]).get(b,{})
            rows[r["race_date"][:7]].append(r)
    with ThreadPoolExecutor(max_workers=6) as pool:files=list(pool.map(loadyear,range(2021,2027)))
    byyear={p.name.split("_")[1].split(".")[0]:p for p in files}
    H=defaultdict(lambda:np.zeros(B));E=defaultdict(lambda:np.zeros(B))
    exact=History(FINE);glob=defaultdict(lambda:np.zeros((3,len(FINE)-1)))
    scores=defaultdict(lambda:np.zeros(6));metrics=defaultdict(lambda:np.zeros(6));cal=defaultdict(lambda:np.zeros((B,4)))
    cache={};counts=Counter()
    feature_file=gzip.open(out/"race_features.csv.gz","wt",encoding="utf-8",newline="")
    feature_writer=None;feature_count=0
    chosen_models=("v4_s5","v4_s20","v4_s5_residual","v4_s20_residual","residual_field","residual_shape_stage")
    def record(m,cohort,name,p,q,o,bi,win,pay):
        p=norm(p);n=scores[m,cohort,name]
        pm=np.bincount(bi,weights=p,minlength=B);qm=np.bincount(bi,weights=q,minlength=B);j=bi[win]
        n+=np.array([1,-math.log(p[win]),float(np.dot(p,p)-2*p[win]+1),-math.log(max(pm[j],1e-15)),math.log(q[win]/p[win]),math.log(qm[j]/max(pm[j],1e-15))])
        if cohort=="all":
            a=cal[m,name];a[:,0]+=np.bincount(bi,minlength=B);a[j,1]+=1;a[:,2]+=pm;a[:,3]+=qm
        ev=p*o
        for lo,hi in RULES:
            sel=(ev>lo)&(ev<=hi);k=int(sel.sum());hit=int(sel[win])
            metrics[m,cohort,name,lo,hi]+=np.array([1,int(k>0),k,hit,hit*pay,float(ev[sel].sum())])
    for year in sorted({m[:4] for m in rows}):
        months=sorted(m for m in rows if m.startswith(year));ids={r["race_id"] for m in months for r in rows[m]}
        books={};conflict=set()
        with gzip.open(byyear[year],"rt",encoding="utf-8") as f:
            for line in f:
                r=json.loads(line);rid=r["race_id"]
                if rid not in ids:continue
                val=(str(r.get("race_type","")),r["odds"].get(BETS[b],{}))
                if rid in books and books[rid]!=val:conflict.add(rid)
                books[rid]=val
        audit["matched_"+year]=len(books)
        for m in months:
            pending=[]
            for r in rows[m]:
                rid=r["race_id"];comp=r["composition"];cars="".join(sorted(comp.replace("/","")));g=len(cars)
                if rid not in books or rid in conflict:continue
                raw,book=books[rid];c,s=typ(raw)
                if c=="不明" or s=="不明":audit["unknown_stage"]+=1;continue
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
                # Same band for official payout and the corresponding final odds.
                bi=np.searchsorted(EDGES,o*100,side="right")-1
                j=int(np.searchsorted(EDGES,pay*100,side="right")-1)
                if bi[win]!=j:audit["boundary_mismatch"]+=1;continue
                q=1/o;q/=q.sum();qm=np.bincount(bi,weights=q,minlength=B)
                fi=np.searchsorted(FINE,o,side="right")-1
                K=keys(comp,c,s);kk={n:(n,K[n]) for n in LEVELS}
                pending.append((kk,comp,g,L,fi,q,win,j,qm))
                audit["eligible"]+=1
                if H[kk["field"]].sum()<100:audit["warmup"]+=1;continue
                audit["evaluated"]+=1
                en,hn,ex=getdiag(exact.get(comp,L,0),fi);a=glob[g]
                gp=(a[1,fi]+20*q)/(a[0,fi]+20)
                v4=norm((hn+5*gp)/(en+5));v420=norm((hn+20*gp)/(en+20))
                offset=norm(q*(hn+10)/(ex+10))
                P={"market":q,"v4_s5":v4,"v4_s20":v420,"exact_offset10":offset}
                # Historical observed winning-band distribution projected onto today's available odds bands.
                a0=50 if b=="trio" else 200
                D={"field":prob(H,kk["field"],np.ones(B)/B,a0)}
                for n in ("shape","class","stage","shape_stage"):
                    D[n]=prob(H,kk[n],D[PARENT[n]],a0)
                # Market-relative band residuals: observed counts vs sum of market band probabilities.
                # A parent correction supplies the prior for sparse groups, not raw payouts.
                R={"field":(H[kk["field"]]+50)/(E[kk["field"]]+50)}
                for n in ("shape","class","stage","shape_stage"):
                    R[n]=(H[kk[n]]+50*R[PARENT[n]])/(E[kk[n]]+50)
                for n in ("field","stage","shape_stage"):
                    for w in (.25,.5,1.):
                        P["prior_"+n+"_"+str(w)]=project(q,bi,D[n],w)
                    P["residual_"+n]=norm(q*R[n][bi])
                for name,p in (("v4_s5",v4),("v4_s20",v420),("exact_offset10",offset)):
                    for w in (.5,1.):
                        P[name+"_payout_"+str(w)]=project(p,bi,D["shape_stage"],w)
                    P[name+"_residual"]=norm(p*R["shape_stage"][bi])
                # A hybrid fixes band mass using calibrated market, retains exact model's within-band ratios.
                target=np.bincount(bi,weights=P["residual_shape_stage"],minlength=B)
                for name,p in (("v4_s5",v4),("v4_s20",v420),("exact_offset10",offset)):
                    P[name+"_market_band"]=project(p,bi,target,1.)
                # Features are constructed solely from current book, announced structure and prior-month histories.
                # Outcome fields are prefixed y_; never used as inputs by the gate.
                support=H[kk["shape_stage"]].sum()
                common={"race_id":rid,"date":r["race_date"],"class":c,"stage":s,
                    "shape":K["shape"][1],"field_size":g,"prior_exact":exact.n[comp],
                    "prior_shape_stage":support,"prior_field":H[kk["field"]].sum(),
                    "prior_stage":H[kk["stage"]].sum(),"prior_class":H[kk["class"]].sum(),
                    "line_count":len(comp.split("/")),"max_line":max(map(len,comp.split("/"))),
                    "single_count":sum(len(x)==1 for x in comp.split("/")),
                    "market_entropy":float(-np.dot(q,np.log(q))),"market_max":float(q.max()),
                    "market_top3":float(np.sort(q)[-3:].sum()),"market_top10":float(np.sort(q)[-10:].sum()),
                    "overround":float(np.sum(1/o)),"support_zero":float(np.mean(en==0)),
                    "support_lt5":float(np.mean(en<5)),"support_mean":float(np.mean(en)),
                    "support_market_mass":float(q[en<5].sum()),
                    "support_hit_cells":float(np.mean(hn>0))}
                for j0 in range(B):
                    common["market_band_"+str(j0)]=float(qm[j0])
                    common["prior_band_"+str(j0)]=float(D["shape_stage"][j0])
                    common["band_correction_"+str(j0)]=float(R["shape_stage"][j0])
                for name in chosen_models:
                    p=P[name];pm=np.bincount(bi,weights=p,minlength=B);ev=p*o
                    row={**common,"model":name,"model_entropy":float(-np.dot(p,np.log(p))),
                        "model_max":float(p.max()),"distance_market":float(np.abs(p-q).sum()/2),
                        "kl_model_market":float(np.dot(p,np.log(p/q))),
                        "band_distance":float(np.abs(pm-qm).sum()/2),
                        "model_top_market_rank":int(np.sum(q>q[np.argmax(p)])),
                        "ev_max":float(ev.max()),"ev_mean":float(ev.mean()),
                        "y_advantage":float(math.log(p[win]/q[win])),
                        "y_band_advantage":float(math.log(pm[bi[win]]/qm[bi[win]]))}
                    for j0 in range(B):row["model_band_"+str(j0)]=float(pm[j0])
                    for lo,hi in RULES:
                        tag="ev1" if lo==1 else "ev20_40"
                        sel=(ev>lo)&(ev<=hi);n0=int(sel.sum())
                        row[tag+"_tickets"]=n0
                        row[tag+"_mass"]=float(p[sel].sum())
                        row[tag+"_market_mass"]=float(q[sel].sum())
                        row[tag+"_mean_odds"]=float(o[sel].mean()) if n0 else 0.
                        row[tag+"_mean_ev"]=float(ev[sel].mean()) if n0 else 0.
                        row["y_"+tag+"_hit"]=int(sel[win])
                        row["y_"+tag+"_return"]=float(pay*sel[win])
                    if feature_writer is None:
                        feature_writer=csv.DictWriter(feature_file,fieldnames=list(row));feature_writer.writeheader()
                    feature_writer.writerow(row);feature_count+=1
                cohorts=["all"]
                if exact.n[comp]>=5:cohorts.append("exact_ge5")
                for name,p in P.items():
                    for cohort in cohorts:record(m,cohort,name,p,q,o,bi,win,pay)
            for kk,comp,g,L,fi,q,win,j,qm in pending:
                exact.update(comp,L,fi,q,win,0)
                a=glob[g];N=a.shape[1];a[0]+=np.bincount(fi,minlength=N);a[1,fi[win]]+=1;a[2]+=np.bincount(fi,weights=q,minlength=N)
                for k in kk.values():H[k][j]+=1;E[k]+=qm
            print("MONTH",b,m,len(pending),flush=True)
        del books
    def save(name,header,data):
        with (out/name).open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.writer(f);w.writerow(header);w.writerows(data)
    def aggregate(store):
        ag=defaultdict(lambda:None)
        for (m,*k),v in store.items():
            for period in ("all",m[:4],"dev" if m[:4]<"2026" else "2026-check"):
                key=(period,*k)
                if ag[key] is None:ag[key]=np.zeros_like(v)
                ag[key]+=v
        return ag
    S=aggregate(scores);M=aggregate(metrics);C=aggregate(cal)
    feature_file.close()
    if not feature_count:raise RuntimeError("No race feature rows")
    print("FEATURE_ROWS",b,feature_count,flush=True)
    def sr(k,v):return (*k,int(v[0]),*(v[1:]/v[0]))
    def mr(k,v):
        n,selected,t,h,p,e=v
        return (*k,int(n),int(selected),int(t),int(h),p,e,p/t if t else "",h/selected if selected else "")
    save("scores.csv",["period","cohort","model","races","logloss","brier","band_logloss","delta_logloss_market","delta_band_logloss_market"],(sr(k,v) for k,v in sorted({**scores,**S}.items())))
    save("historical_returns.csv",["period","cohort","model","ev_lower_exclusive","ev_upper_inclusive","evaluated","selected","tickets","hits","return_units","expected_units","roi","race_hit_rate"],(mr(k,v) for k,v in sorted({**metrics,**M}.items())))
    save("band_calibration.csv",["period","model","payout_lower","payout_upper","candidates","actual_hits","estimated_hits","market_expected_hits"],((*k,EDGES[j],EDGES[j+1],*v[j]) for k,v in sorted({**cal,**C}.items()) for j in range(B)))
    for period in ("all","dev","2026-check"):
        for cohort in ("all","exact_ge5"):
            r=[sr(k,v) for k,v in S.items() if k[:2]==(period,cohort)]
            for row in sorted(r,key=lambda x:x[4])[:5]:print("BEST_SCORE",b,*row,flush=True)
            for row in r:
                if row[2] in ("market","v4_s5","v4_s20","residual_shape_stage","prior_shape_stage_1.0","v4_s20_market_band"):print("COMPARE",b,*row,flush=True)
            rr=[mr(k,v) for k,v in M.items() if k[:2]==(period,cohort) and k[3]==1. and v[2]>=1000]
            for row in sorted(rr,key=lambda x:x[-2],reverse=True)[:5]:print("BEST_RETURN",b,*row,flush=True)
    (out/"audit.json").write_text(json.dumps({"source":REF,"bet":b,"audit":dict(audit),"rules":"historical diagnostic only; all candidates meeting EV range, no point limits","note":"final odds, paired monthly validation, payout bands forecast from past only; band calibration and exact estimates tested separately; dev and 2026 not untouched"},indent=2))
    print("AUDIT",b,json.dumps(dict(audit)),flush=True)
    if not scores:raise RuntimeError("No paired evaluation")
if __name__=="__main__":
    if sys.argv[1:]==["--selftest"]:test();print("SELFTEST_OK")
    else:main()
