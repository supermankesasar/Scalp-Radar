"""Versioned closed-candle cache, no provisional rows in formula windows."""
from decimal import Decimal
from .stream_v2 import validate_raw, STEP

WS_FINAL="WS_FINAL"
REST_HISTORICAL="REST_HISTORICAL"
REST_PROVISIONAL="REST_PROVISIONAL"
REST_RECONCILED="REST_RECONCILED"
CONFLICT="CONFLICT"
VERIFIED={WS_FINAL,REST_HISTORICAL,REST_RECONCILED}
SETTLE_MS=10000  # experimental lower bound, not exchange guarantee

def canonical(row):
    if len(row)<11:raise ValueError("Missing native fields")
    # Preserve exact decimal equality instead of comparing binary floats.
    d=tuple(Decimal(str(x)) for x in row[:11])
    if any(not x.is_finite() for x in d):raise ValueError("Nonfinite candle")
    if any(d[i]!=d[i].to_integral_value() for i in (0,6,8)):
        raise ValueError("Nonintegral timestamp/count")
    validate_raw(row)
    return d

def ws_row(k):
    return [k["t"],k["o"],k["h"],k["l"],k["c"],k["v"],k["T"],k["q"],k["n"],k["V"],k["Q"]]

class Store:
    def __init__(self):
        self.rows={}
        self.revisions=[]
        self._numeric={}
        self.feed_version=None
    def put(self, row, kind, observed, request_start=None):
        d=canonical(row);cut=int(d[6])+1
        old=self.rows.get(cut)
        if kind=="REST":
            if request_start is None:raise ValueError("Missing request start")
            if request_start<cut+SETTLE_MS:
                # Diagnostic only; not eligible for later confirmation.
                return "EARLY_REST_IGNORED"
            kind=REST_PROVISIONAL
            if old and old[0]==WS_FINAL:
                if old[1]==d:return "REST_MATCH_WS"
                self.revisions.append((cut,"REST_DIFF_WS"))
                return "REST_DIFF_WS"  # never overwrite observed final with REST
            if old and old[0]==REST_PROVISIONAL and old[1]==d and request_start>old[2]:
                kind=REST_RECONCILED
        if old:
            if old[0]==CONFLICT:return CONFLICT
            if kind==WS_FINAL and old[0]==WS_FINAL and old[1]!=d:
                self.rows[cut]=(CONFLICT,d,observed)
                self.revisions.append((cut,"WS_CONFLICT"))
                return CONFLICT
            if kind==REST_PROVISIONAL and old[0] in VERIFIED:
                if old[1]==d:return "REST_MATCH_CACHE"
                self.rows[cut]=(CONFLICT,d,observed)
                self.revisions.append((cut,"REST_CONFLICT_CACHE"))
                return CONFLICT
            if kind==WS_FINAL and old[1]!=d:
                self.revisions.append((cut,"WS_REVISION_"+old[0]))
            elif old[0]==kind and old[1]==d:
                return "DUPLICATE"
        self.rows[cut]=(kind,d,observed)
        if len(self.rows)>410:
            for stale in sorted(self.rows)[:-410]:
                del self.rows[stale]
                self._numeric.pop(stale,None)
        return kind
    def conflict(self,cut):
        if cut in self.rows:
            _,d,t=self.rows[cut];self.rows[cut]=(CONFLICT,d,t)
    def state(self,cut):
        return self.rows.get(cut,("MISSING",None,None))[0]
    def window_and_signature(self,cut,asof):
        rows=[];signature=[]
        for t in range(cut,cut-400*STEP,-STEP):
            item=self.rows.get(t)
            if not item or item[0] not in VERIFIED or item[2]>asof:break
            cached=self._numeric.get(t)
            if cached is None or cached[0] is not item:
                cached=(item,tuple(validate_raw(item[1])))
                self._numeric[t]=cached
            # Consumers receive independent lists; cached values are immutable.
            rows.append(list(cached[1]))
            signature.append((t,item))
        if len(rows)<305:return None,None
        return list(reversed(rows)),tuple(signature)
    def window(self,cut,asof):
        return self.window_and_signature(cut,asof)[0]
    def signature(self,cut,asof):
        out=[]
        for t in range(cut,cut-400*STEP,-STEP):
            item=self.rows.get(t)
            if not item or item[0] not in VERIFIED or item[2]>asof:break
            out.append((t,item))
        return tuple(out) if len(out)>=305 else None
    def missing(self,cut):
        return [t for t in range(cut-304*STEP,cut+1,STEP)
                if self.state(t) not in VERIFIED and self.state(t)!=CONFLICT]
