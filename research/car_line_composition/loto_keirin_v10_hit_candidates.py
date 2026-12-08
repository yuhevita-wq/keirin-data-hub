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
    reference={r["race_id"]:r for r in json.loads(Path("hit_examples.json").read_text())}
    wanted=set(reference)
    examples={}
    expected_counts={rid:r["ev1_tickets"] for rid,r in reference.items()}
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
                if rid not in wanted:continue
                assert H[kk["field"]].sum()>=100
                en,hn,ex=getdiag(exact.get(comp,L,0),fi);a=glob[g]
                gp=(a[1,fi]+20*q)/(a[0,fi]+20)
                v4=norm((hn+5*gp)/(en+5))
                R={"field":(H[kk["field"]]+50)/(E[kk["field"]]+50)}
                for n in ("shape","class","stage","shape_stage"):
                    R[n]=(H[kk[n]]+50*R[PARENT[n]])/(E[kk[n]]+50)
                p=norm(v4*R["shape_stage"][bi]);ev=p*o
                idx=np.flatnonzero(ev>1)
                assert len(idx)==expected_counts[rid],(rid,len(idx))
                row={"race_id":rid,"date":r["race_date"],"class":c,"stage":s,"composition":comp,"result":truth[0],"payout":pay*100,"hit":bool(win in idx),"mean_odds":float(o[idx].mean()),"mean_ev":float(ev[idx].mean()),"mass":float(p[idx].sum()),"candidates":[{"combination":legal[i],"odds":float(o[i]),"probability":float(p[i]),"ev":float(ev[i])} for i in idx]}
                ref=reference[rid]
                assert row["hit"] and np.isclose(row["mean_odds"],ref["ev1_mean_odds"]) and np.isclose(row["mean_ev"],ref["ev1_mean_ev"]) and np.isclose(row["mass"],ref["ev1_mass"])
                row.update(side=ref["side"],pred=ref["pred"])
                examples[rid]=row
                print("CANDIDATES",json.dumps(row,ensure_ascii=False),flush=True)
            for kk,comp,g,L,fi,q,win,j,qm in pending:
                exact.update(comp,L,fi,q,win,0)
                a=glob[g];N=a.shape[1];a[0]+=np.bincount(fi,minlength=N);a[1,fi[win]]+=1;a[2]+=np.bincount(fi,weights=q,minlength=N)
                for k in kk.values():H[k][j]+=1;E[k]+=qm
            print("MONTH",b,m,len(pending),flush=True)
        del books
    assert set(examples)==wanted,(set(examples),wanted)
    Path("hit_race_candidates.json").write_text(json.dumps(examples,ensure_ascii=False,indent=2))
    print("ALL_SIX_VERIFIED",flush=True)
if __name__=="__main__":main()
