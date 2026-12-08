import csv,gzip,io,json,zipfile,sys
from collections import defaultdict,Counter
from itertools import combinations,permutations
from pathlib import Path
p=Path(sys.argv[1]); out=Path(sys.argv[2]);out.mkdir(exist_ok=True,parents=True)
if p.suffix=='.zip':
 z=zipfile.ZipFile(p); f=io.TextIOWrapper(gzip.GzipFile(fileobj=z.open('one_race_one_row.csv.gz')),encoding='utf-8')
else: f=gzip.open(p,'rt',encoding='utf-8')
months=defaultdict(list)
for r in csv.DictReader(f):
 months[r['race_date'][:7]].append((r['composition'],json.loads(r['winning_selections_json']),json.loads(r['payouts_json'])))
f.close()
# All legal selections, including zero-frequency candidates, ensure identical races for all k.
# Frame coupons excluded because frame eligibility mapping is not validated.
hist=defaultdict(Counter); n=Counter(); metrics=defaultdict(Counter); byyear=defaultdict(Counter)
for month,rows in sorted(months.items()):
 for key,labels,paid in rows:
  for b,truth in labels.items():
   support=n[key,b]; c=hist[key,b]
   if support<5: continue
   band='5-19' if support<20 else '20-49' if support<50 else '50+'
   cars=sorted(key.replace('/',''))
   if b in ('exacta','trifecta'): candidates=permutations(cars,2 if b=='exacta' else 3)
   elif b in ('quinella','wide','trio'): candidates=combinations(cars,3 if b=='trio' else 2)
   else: continue
   legal=['-'.join(x) for x in candidates]
   if len(legal)<10: continue
   ranked=sorted(legal,key=lambda s:(-c[s],s))[:10]
   hit=False; yen=0
   for k,s in enumerate(ranked,1):
    hit=hit or s in truth; yen+=paid.get(b,{}).get(s,0)
    for m in (metrics[b,band,k],byyear[month[:4],b,band,k]):
     m['races']+=1;m['hits']+=hit
     if b in paid: m['paid_races']+=1;m['cost']+=100*k;m['return']+=yen
 for key,labels,paid in rows:
  for b,truth in labels.items(): hist[key,b].update(truth);n[key,b]+=1
def save(name,metrics,keys):
 with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(keys+['races','hits','hit_rate','paid_races','stake_yen','return_yen','return_rate'])
  for key,m in sorted(metrics.items()):w.writerow([*key,m['races'],m['hits'],m['hits']/m['races'],m['paid_races'],m['cost'],m['return'],m['return']/m['cost'] if m['cost'] else ''])
save('topk_summary.csv',metrics,['bet','prior_examples','top_k']);save('topk_yearly.csv',byyear,['year','bet','prior_examples','top_k'])
for (b,band,k),m in sorted(metrics.items()):
 if band=='50+':print(b,k,m['races'],round(100*m['hits']/m['races'],2),round(100*m['return']/m['cost'],2))
