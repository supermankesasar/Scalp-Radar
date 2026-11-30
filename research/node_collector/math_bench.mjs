import {performance} from 'node:perf_hooks';
const N=522,B=240;
const rows=Array.from({length:N},(_,s)=>Array.from({length:B},(_,i)=>[100+(s%19)*.1+i*.001+((i*17+s*13)%31)*.01,1+((i*7+s)%23)*.1]));
function compute(){let total=0;for(const r of rows){let e=r[0][0],atr=0,prev=e,vol=0;for(const [p,v] of r){e+=(p-e)*2/22;atr+=(Math.abs(p-prev)-atr)/14;prev=p;vol+=v;}let avg=0;for(const [p,v] of r.slice(-20))avg+=p;avg/=20;let ss=0;for(const [p,v] of r.slice(-20))ss+=(p-avg)**2;let sd=Math.sqrt(ss/20);total+=e+atr+sd+vol;}return total;}
for(let i=0;i<5;i++)compute();let t=[],v;for(let i=0;i<20;i++){let a=performance.now();v=compute();t.push(performance.now()-a);}t.sort((a,b)=>a-b);console.log(JSON.stringify({medianMs:(t[9]+t[10])/2,minMs:t[0],checksum:v,pairs:N,bars:B}));
