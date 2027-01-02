"""Bounded public evidence for otherwise unverified, canonical Gate Futures pairs.

The market-data route never queries Binance's restricted Futures API. Alpha
chain+token evidence alone is insufficient: Gate must explicitly identify the
same canonical Binance Futures instrument as its current index constituent.
"""
import asyncio
from collections import defaultdict
import json
import math
import re
import sqlite3
import time
from urllib.error import HTTPError
from urllib.parse import quote

from scanner import binance_list as listings

ALPHA_URL='https://www.binance.com/bapi/defi/v1/public/wallet-direct/buw/wallet/cex/alpha/all/token/list'
GATE_ROOT='https://api.gateio.ws/api/v4/futures/usdt'
KIND='gate-identity:v1:futures'
REFRESH=15*60*1000
TTL=30*60*1000
MAX_ROWS=1024
MAX_BYTES=512*1024
PACE=.4
NETWORK={'BSC':('56','BSC'),'BASEEVM':('8453','Base'),'ETH':('1','Ethereum'),
         'SOL':('CT_501','Solana'),'ARBEVM':('42161','Arbitrum')}


def ms():
    return int(time.time()*1000)


def normal(value):
    return ''.join(value.split()).casefold() if isinstance(value,str) else ''


def address(chain,value):
    if not isinstance(value,str):return None
    if chain not in NETWORK:return None
    if chain=='SOL':
        return value if re.fullmatch(r'[1-9A-HJ-NP-Za-km-z]{32,44}',value) else None
    return value.lower() if re.fullmatch(r'0x[0-9a-fA-F]{40}',value) else None


def candidates(rows,rejected,assets):
    """Current native products, tick/multiplier checked by Public, unambiguous asset."""
    by_code=defaultdict(list)
    owners=defaultdict(list)
    for a in assets:
        if not isinstance(a,dict):return {}
        code=a.get('currency')
        by_code[code].append(a)
        chains=a.get('chains')
        if not isinstance(chains,list):continue
        for x in chains:
            if not isinstance(x,dict):continue
            chain=x.get('name')
            addr=address(chain,x.get('addr'))
            if addr:owners[chain,addr].append(code)
    out={}
    for symbol,(native,mult,tick) in rejected.items():
        base=symbol[:-4]
        if symbol not in rows or native!=base+'_USDT' or base.startswith(('1000','1M','1K')):continue
        if not 0<float(mult)<math.inf or not 0<float(tick)<math.inf:continue
        aa=by_code[base]
        if len(aa)!=1:continue
        a=aa[0]
        if (not normal(a.get('name')) or a.get('category')!=[] or a.get('delisted') is not False
                or a.get('trade_disabled') is not False or a.get('chain') in (None,'','ITSNOTACHAIN')
                or not isinstance(a.get('chains'),list)):continue
        security=a.get('tokenized_security_info')
        if security is not None and (not isinstance(security,dict) or security.get('current_multiplier')
                                     or security.get('underlying') not in (None,'',base)):continue
        links=[]
        for x in a['chains']:
            if not isinstance(x,dict):continue
            chain=x.get('name')
            addr=address(chain,x.get('addr'))
            if (addr and owners[chain,addr]==[base]
                    and len([r for r in a['chains'] if isinstance(r,dict) and r.get('name')==chain])==1):
                links.append([chain,addr])
        if links:
            out[symbol]=dict(native=native,mult=mult,tick=str(tick),gateName=a['name'],
                             full=rows[symbol][0],links=links)
    return out if len(out)<=MAX_ROWS else {}


def matching_alpha(context,alpha):
    """One Alpha record total, including old/offline entries; no alias guessing."""
    by_symbol=defaultdict(list)
    by_contract=defaultdict(list)
    for x in alpha:
        if not isinstance(x,dict):raise ValueError('Invalid Alpha catalog row')
        symbol=x.get('symbol')
        if not isinstance(symbol,str):raise ValueError('Missing Alpha symbol')
        by_symbol[symbol.casefold()].append(x)
        chain=next((k for k,v in NETWORK.items() if v==(x.get('chainId'),x.get('chainName'))),None)
        addr=address(chain,x.get('contractAddress'))
        if addr:by_contract[chain,addr].append(symbol.casefold())
    out={}
    for s,c in context.items():
        b=s[:-4].casefold()
        rows=by_symbol[b]
        if len(rows)!=1:continue
        x=rows[0]
        if (x.get('offline') is not False or x.get('offsell') is not False or x.get('stockState') is not False
                or type(x.get('denomination')) is not int or x['denomination']!=1
                or not normal(x.get('name')) or not isinstance(x.get('alphaId'),str) or not x['alphaId']):continue
        # Known canonical full names must not contradict the asset evidence.
        full=normal(c['full'])
        if full and full not in (b,normal(x['name']),normal(c['gateName'])):continue
        match=[]
        for chain,addr in c['links']:
            if (NETWORK[chain]==(x.get('chainId'),x.get('chainName'))
                    and address(chain,x.get('contractAddress'))==addr
                    and by_contract[chain,addr]==[b]):
                match.append([chain,addr])
        if len(match)!=1:continue
        chain,addr=match[0]
        out[s]=dict(native=c['native'],mult=c['mult'],gateName=c['gateName'],alphaName=x['name'],
                    alphaId=x['alphaId'],chain=chain,chainId=x['chainId'],address=addr)
    return out


def index_result(doc,native,now):
    """Positive exact current link, negative current evidence, or unavailable."""
    if (not isinstance(doc,dict) or doc.get('index')!=native or type(doc.get('time')) is not int
            or not now-120000<=doc['time']<=now+10000 or not isinstance(doc.get('constituents'),list)
            or not all(isinstance(r,dict) for r in doc['constituents'])):
        return None
    rows=[r for r in doc['constituents'] if r.get('exchange')=='BinanceFutures']
    if len(rows)!=1 or rows[0].get('symbols')!=[native]:return False
    try:
        if not (0<float(rows[0]['weight'])<=1 and 0<float(rows[0]['price'])<math.inf):return False
    except (ValueError,TypeError,KeyError,OverflowError):
        return False
    return doc['time']


def _row_valid(row,now):
    try:
        return (isinstance(row,dict) and type(row['verified']) is int and type(row['sourceTime']) is int
                and type(row['expiry']) is int and 0<row['verified']<=now<row['expiry']==row['verified']+TTL
                and row['verified']-120000<=row['sourceTime']<=row['verified']+10000
                and type(row['alphaChecked']) is int and 0<=row['verified']-row['alphaChecked']<=REFRESH
                and all(isinstance(row[k],str) and len(bytes.fromhex(row[k]))==32 for k in ('alphaHash','indexHash'))
                and NETWORK[row['chain']][0]==row['chainId']
                and address(row['chain'],row['address'])==row['address'] and bool(row['address'])
                and isinstance(row['native'],str) and 0<float(row['mult'])<math.inf
                and all(isinstance(row[k],str) and row[k].strip() for k in ('gateName','alphaName','alphaId')))
    except (KeyError,TypeError,ValueError,OverflowError):
        return False


def current(context,snapshot,now):
    """Recheck every cached proof against current Gate metadata; no network."""
    valid={}
    for s,row in snapshot.get('rows',{}).items():
        c=context.get(s)
        if not c or not _row_valid(row,now):continue
        if (row['native']!=c['native'] or row['mult']!=c['mult'] or row['gateName']!=c['gateName']
                or [row['chain'],row['address']] not in c['links']):continue
        full=normal(c['full'])
        if full and full not in (s[:-4].casefold(),normal(row['alphaName']),normal(c['gateName'])):continue
        valid[s]=row
    return valid


def empty(sha):
    return dict(schema=1,canonical=sha,attempt=0,nextAttempt=0,rows={})


def load(archive,sha,now):
    if archive is None:return empty(sha)
    try:
        with archive.read_db() as db:
            x=db.execute("SELECT source_ts,payload FROM market_observations WHERE kind=? AND symbol='USDT' "
                         "AND length(payload)<=?",(KIND,MAX_BYTES)).fetchall()
        if len(x)!=1:return empty(sha)
        digest,data=json.loads(x[0][1])
        if (not isinstance(data,dict) or data['schema']!=1 or data['canonical']!=sha
                or data['attempt']!=x[0][0] or type(data['attempt']) is not int
                or type(data['nextAttempt']) is not int or not 0<=data['attempt']<=now
                or not data['attempt']<=data['nextAttempt']<=data['attempt']+6*3600*1000+60000
                or not isinstance(data['rows'],dict) or len(data['rows'])>MAX_ROWS
                or digest!=listings.fingerprint(data)):return empty(sha)
        return data
    except (sqlite3.Error,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return empty(sha)


def save(archive,data):
    if archive is None:return False
    raw=json.dumps([listings.fingerprint(data),data],separators=(',',':'),allow_nan=False)
    if len(raw.encode())>MAX_BYTES:return False
    try:
        with archive.db() as db:
            existing=db.execute("SELECT source_ts FROM market_observations WHERE kind=? AND symbol='USDT'",(KIND,)).fetchall()
            if len(existing)>1 or existing and existing[0][0]>data['attempt']:return False
            if getattr(archive,'max_bytes',None):archive._make_space(db)
            # Pruning can remove this rolling metadata row; update/insert after pruning.
            if not db.execute("UPDATE market_observations SET source_ts=?,received_at=?,payload=? WHERE kind=? AND symbol='USDT'",
                              (data['attempt'],ms(),raw,KIND)).rowcount:
                db.execute("INSERT INTO market_observations VALUES(?,?,?,?,?)",(KIND,'USDT',data['attempt'],ms(),raw))
        return True
    except sqlite3.Error:
        return False


async def refresh(archive,sha,context,request_index,wait_gate,throttle_gate,*,now=ms,pace=PACE):
    """One cancellable, bounded pass. Failures never advance evidence expiry."""
    start=now()
    old=await asyncio.to_thread(load,archive,sha,start)
    if start<old['nextAttempt'] or not context:return False
    rows=current(context,old,start)
    next_attempt=start+REFRESH
    try:
        payload,alpha_hash=await asyncio.to_thread(listings.fetch,ALPHA_URL)
        alpha_checked=now()
        if len(bytes.fromhex(alpha_hash))!=32:raise ValueError('Invalid Alpha evidence digest')
        if (not isinstance(payload,dict) or payload.get('success') is not True or payload.get('code')!='000000'
                or not isinstance(payload.get('data'),list) or not 0<len(payload['data'])<=10000):
            raise ValueError('Invalid Alpha catalog')
        matching=matching_alpha(context,payload['data'])
        # A successful current catalog can revoke conflicting evidence immediately.
        rows={s:r for s,r in rows.items() if s in matching and
              all(r[k]==v for k,v in matching[s].items())}
    except (OSError,ValueError,TypeError,KeyError) as exc:
        if isinstance(exc,HTTPError) and exc.code in (403,451):next_attempt=start+6*3600*1000
        saved=await asyncio.to_thread(save,archive,dict(empty(sha),attempt=start,nextAttempt=next_attempt,rows=rows))
        return saved and rows!=old['rows']
    for s,evidence in matching.items():
        await wait_gate()
        try:
            doc=await asyncio.to_thread(request_index,GATE_ROOT,'/index_constituents/'+quote(evidence['native'],safe=''))
            checked=now()
            value=index_result(doc,evidence['native'],checked)
            if value is False:rows.pop(s,None)
            elif value is not None:
                rows[s]=dict(evidence,sourceTime=value,verified=checked,expiry=checked+TTL,
                             alphaChecked=alpha_checked,alphaHash=alpha_hash,indexHash=listings.fingerprint(doc))
        except HTTPError as exc:
            if exc.code in (418,429,403,451):
                if exc.code in (418,429):throttle_gate(exc)
                if exc.code in (403,451):next_attempt=start+6*3600*1000
                break
        except (OSError,ValueError,TypeError,KeyError):
            pass
        await asyncio.sleep(pace)
    # Preserve only still-valid previous evidence; never extend on failed calls.
    rows=current(context,dict(rows=rows),now())
    saved=await asyncio.to_thread(save,archive,dict(empty(sha),attempt=start,nextAttempt=next_attempt,rows=rows))
    return saved and rows!=old['rows']
