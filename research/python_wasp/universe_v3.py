"""Raw exchangeInfo selection. All active USDT crypto perps; explicit gold exception."""
from collections import Counter

GOLD={"XAUUSDT","XAUUSDUSDT","XAUTUSDT","PAXGUSDT"}
def discover(info):
    rows=info.get("symbols")
    if not isinstance(rows,list):raise ValueError("Missing exchangeInfo symbols")
    eligible={};excluded=Counter()
    for m in rows:
        s=m.get("symbol")
        if m.get("status")!="TRADING":excluded["STATUS_"+str(m.get("status"))]+=1;continue
        if m.get("quoteAsset")!="USDT" or m.get("marginAsset")!="USDT":
            excluded["NON_USDT"]+=1;continue
        c=m.get("contractType");u=str(m.get("underlyingType") or "").upper()
        if c not in ("PERPETUAL","TRADIFI_PERPETUAL"):
            excluded["CONTRACT_"+str(c)]+=1;continue
        gold=s in GOLD
        # COIN/CRYPTO are native crypto categories. Fail closed on unexpected
        # underlying classifications; never admit a stock by name heuristic.
        if not gold and (c!="PERPETUAL" or u not in ("COIN","CRYPTO")):
            excluded["NON_CRYPTO_OR_UNKNOWN"]+=1;continue
        if not isinstance(s,str) or not s or s in eligible:raise ValueError("Invalid/duplicate eligible symbol")
        eligible[s]={"contractType":c,"baseAsset":m.get("baseAsset"),
                     "underlyingType":m.get("underlyingType"),"onboardDate":m.get("onboardDate"),
                     "cohort":"GOLD" if gold else "CRYPTO"}
    if not eligible:raise ValueError("No eligible crypto/gold USDT perpetuals")
    return dict(sorted(eligible.items())),dict(excluded)

def minute_limit(info):
    limits=[int(x["limit"]) for x in info.get("rateLimits",[]) if x.get("rateLimitType")=="REQUEST_WEIGHT"
            and x.get("interval")=="MINUTE" and x.get("intervalNum")==1]
    if not limits or min(limits)<=0:raise ValueError("Missing exchange request-weight limit")
    return min(limits)
