import json,time,statistics
N=522; B=240
rows=[[(100+(s%19)*.1+i*.001+((i*17+s*13)%31)*.01,1+((i*7+s)%23)*.1) for i in range(B)] for s in range(N)]
def compute():
 total=0.
 for r in rows:
  e=r[0][0];atr=0.;prev=e;vol=0.
  for p,v in r:
   e+=(p-e)*2/22;atr+=(abs(p-prev)-atr)/14;prev=p;vol+=v
  avg=sum(p for p,v in r[-20:])/20
  sd=(sum((p-avg)**2 for p,v in r[-20:])/20)**.5
  total+=e+atr+sd+vol
 return total
for _ in range(5):compute()
t=[]
for _ in range(20):
 a=time.perf_counter();v=compute();t.append((time.perf_counter()-a)*1000)
print(json.dumps({'medianMs':statistics.median(t),'minMs':min(t),'checksum':v,'pairs':N,'bars':B}))
