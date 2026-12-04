"""Offline matched cache microbenchmark; no network, no production data."""
import argparse
from decimal import Decimal
from statistics import median
from time import perf_counter
from .integrity_v3 import Store, STEP, VERIFIED, REST_HISTORICAL, WS_FINAL, validate_raw

def reference_window(store,cut,asof):
    rows=[]
    for t in range(cut,cut-400*STEP,-STEP):
        item=store.rows.get(t)
        if not item or item[0] not in VERIFIED or item[2]>asof:break
        rows.append(validate_raw(item[1]))
    if len(rows)<305:return None
    return list(reversed(rows))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pairs",type=int,default=520,choices=range(1,1001),metavar="1..1000")
    p.add_argument("--rounds",type=int,default=5,choices=range(1,21),metavar="1..20")
    a=p.parse_args()
    cut=1800000060000
    stores=[]
    for b in range(a.pairs):
        st=Store()
        for i in range(399,-1,-1):
            t=cut-i*STEP
            price=Decimal(100+b)/100+Decimal(i)/10000
            st.put([t-STEP,price,price+1,price-Decimal(".01"),price,10,t-1,1000,8,4,400],
                   REST_HISTORICAL,cut-1)
        raw,signature=st.window_and_signature(cut,cut)
        assert raw==reference_window(st,cut,cut) and signature==st.signature(cut,cut)
        raw[0][4]=999
        assert st.window(cut,cut)==reference_window(st,cut,cut)
        stores.append(st)
    baseline=[];candidate=[]
    for run in range(a.rounds):
        # Simulate the next verified close, one additional conversion per warm cache.
        cut+=STEP
        for b,st in enumerate(stores):
            price=Decimal(100+b)/100+Decimal(run)/10000
            st.put([cut-STEP,price,price+1,price-Decimal(".01"),price,10,cut-1,1000,8,4,400],
                   WS_FINAL,cut+10)
        asof=cut+10
        def old():
            for st in stores:reference_window(st,cut,asof);st.signature(cut,asof)
        def new():
            for st in stores:st.window_and_signature(cut,asof)
        # Alternate run order to reduce systematic warm-up bias.
        for fn,result in ((old,baseline),(new,candidate)) if run%2==0 else ((new,candidate),(old,baseline)):
            t=perf_counter();fn();result.append((perf_counter()-t)*1000)
        for st in stores:
            assert st.window_and_signature(cut,asof)==(reference_window(st,cut,asof),st.signature(cut,asof))
    print(f"Exact window/signature parity: {a.pairs} pairs x {a.rounds} rolling cuts")
    print("reference_ms",baseline)
    print("candidate_ms",candidate)
    print("median_ms",median(baseline),median(candidate),"speedup",median(baseline)/median(candidate))
    print("Scope: cache-window preparation only; not end-to-end or strategy performance.")

if __name__=="__main__":main()
