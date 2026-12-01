"""Public MEXC Futures Protobuf decoder, independent of Binance data.
Wire-compatible PUBLIC subset of official mexcdevelop/websocket-future-proto
(main inspected 2026-11-30, reported revision 033825833318b4bc3add4481997e9f76005c6483).
Source schema Apache-2.0; see docs/knowledge/PYTHON_WASP_STACK.md (PR21 provenance).
Requires optional google.protobuf runtime; no private endpoints or credentials.
"""
import math
from google.protobuf import descriptor_pb2 as dp, descriptor_pool, message_factory

URL = 'wss://contract.mexc.com/edge?Trans-Protocol=Protobuf'
SCHEMA_REVISION = '033825833318b4bc3add4481997e9f76005c6483'
MAX_FRAME = 4 * 1024 * 1024
F = dp.FieldDescriptorProto
S,I,L,M = F.TYPE_STRING,F.TYPE_INT32,F.TYPE_INT64,F.TYPE_MESSAGE
fd = dp.FileDescriptorProto(name='mexc_public_subset.proto',package='scalp.mexc',syntax='proto3')
def message(name,fields,oneof=False):
    obj=fd.message_type.add(name=name)
    if oneof:obj.oneof_decl.add(name='data')
    for name,num,kind,*rest in fields:
        field=obj.field.add(name=name,number=num,type=kind,label=F.LABEL_OPTIONAL)
        if kind==M:
            field.type_name='.scalp.mexc.'+rest[0]
            if len(rest)>1 and rest[1]:field.label=F.LABEL_REPEATED
            if oneof:field.oneof_index=0
    return obj
message('Deal',[('p',1,S),('v',2,S),('t',3,I),('o',4,I),('m',5,I),('ts',6,L),('i',7,L),('cts',8,L)])
message('Deals',[('deals',1,M,'Deal',True)])
message('DepthItem',[('price',1,S),('vol',2,S),('count',3,I)])
message('DepthInfo',[('asks',1,M,'DepthItem',True),('bids',2,M,'DepthItem',True),('version',3,L),('cts',4,L)])
message('DepthMerge',[('asks',1,M,'DepthItem',True),('bids',2,M,'DepthItem',True),('beginVersion',3,L),('endVersion',4,L),('timestamp',5,L),('cts',6,L)])
# Interval is an enum in the source; int32 uses the identical protobuf varint wire type.
message('WsKLine',[('symbol',1,S),('interval',2,I),('t',3,L),('o',4,S),('c',5,S),('h',6,S),('l',7,S),('a',8,S),('q',9,S)])
message('TickerDetail',[(k,i,S) for i,k in enumerate(('symbol','lastPrice','riseFallRate','fairPrice','indexPrice','volume24','amount24','maxBidPrice','minAskPrice','lower24Price','high24Price'),1)]+[('timestamp',12,L),('bid1',13,S),('ask1',14,S),('holdVol',15,S),('riseFallValue',16,S),('fundingRate',17,S)])
message('FundingRate',[('symbol',1,S),('rate',2,S),('nextSettleTime',3,L),('fundingType',4,L)])
message('FairPrice',[('symbol',1,S),('price',2,S)])
message('IndexPrice',[('symbol',1,S),('price',2,S)])
message('ContractWrapper',[('symbol',1,S),('channel',2,S),('ts',3,L),('indexPrice',2001,M,'IndexPrice'),('deal',2005,M,'Deal'),('deals',2006,M,'Deals'),('fairPrice',2013,M,'FairPrice'),('depthInfo',2015,M,'DepthInfo'),('depthMerge',2016,M,'DepthMerge'),('tickerDetail',2017,M,'TickerDetail'),('wsKline',2101,M,'WsKLine'),('fundingRate',2102,M,'FundingRate')],True)
pool=descriptor_pool.DescriptorPool()
pool.Add(fd)
Wrapper=message_factory.GetMessageClass(pool.FindMessageTypeByName('scalp.mexc.ContractWrapper'))
INTERVALS={2:'1m',3:'5m',4:'15m',6:'1h',7:'4h'}

def number(x,positive=False):
    try:
        v=float(x)
        return v if math.isfinite(v) and (not positive or v>0) else None
    except (ValueError,TypeError,OverflowError):return None

def timestamp(x):
    return int(x) if 10**12<=x<10**14 else None

def decode(frame,received_ms,contract_sizes):
    """Return public normalized observations. No claim of sequence completeness.
    contract_sizes: verified linear USDT symbol -> base units per contract.
    """
    if not isinstance(frame,bytes) or not 0<len(frame)<=MAX_FRAME:raise ValueError('invalid binary frame')
    w=Wrapper();w.ParseFromString(frame)
    kind=w.WhichOneof('data')
    if not kind:return []
    x=getattr(w,kind);symbol=w.symbol or getattr(x,'symbol','')
    if symbol not in contract_sizes:return []
    size=number(contract_sizes[symbol],True)
    if size is None:return []
    src=timestamp(w.ts)
    if src is None:return []
    base={'exchange':'MEXC','symbol':symbol,'channel':w.channel,'receivedAt':received_ms,'sourceTs':src,'contractSize':size,'schema':SCHEMA_REVISION}
    if kind in ('deal','deals'):
        if w.channel!='push.deal':return []
        out=[]
        for v in ([x] if kind=='deal' else x.deals):
            p,q=number(v.p,True),number(v.v,True);t=timestamp(v.ts)
            if p is None or q is None or t is None or v.t not in (1,2):continue
            qty=q*size;notional=p*qty
            if not math.isfinite(notional):continue
            out.append(dict(base,kind='trade',sourceTs=t,matchTs=timestamp(v.cts),tradeId=v.i or None,
                price=p,contracts=q,baseQty=qty,quoteQty=notional,side='BUY' if v.t==1 else 'SELL',
                positionChangeCode=v.o or None,selfTradeCode=v.m or None,completeTape=False))
        return out
    if kind=='wsKline':
        tf=INTERVALS.get(x.interval);o,h,l,c=[number(v,True) for v in (x.o,x.h,x.l,x.c)]
        q,a=number(x.q),number(x.a)
        if not tf or not 10**9<=x.t<10**11 or None in (o,h,l,c,q,a) or min(q,a)<0 or h<max(o,l,c) or l>min(o,c):return []
        return [dict(base,kind='candle_update',interval=tf,openAt=x.t*1000,open=o,high=h,low=l,close=c,
            volumeRaw=q,amountRaw=a,closed=None,takerBuyQuote=None)]
    if kind in ('depthInfo','depthMerge'):
        def levels(side):
            result=[]
            for v in side:
                p,q=number(v.price,True),number(v.vol)
                if p is None or q is None or q<0:raise ValueError('invalid depth level')
                result.append([p,q*size])
            return result
        return [dict(base,kind='depth_update',bids=levels(x.bids),asks=levels(x.asks),snapshotVerified=False,
            version=getattr(x,'version',None),beginVersion=getattr(x,'beginVersion',None),endVersion=getattr(x,'endVersion',None),matchTs=timestamp(x.cts))]
    if kind=='tickerDetail':
        bid,ask=number(x.bid1,True),number(x.ask1,True)
        oi=number(x.holdVol);p=number(x.lastPrice,True)
        return [dict(base,kind='ticker',price=p,bid=bid,ask=ask,
            spreadPct=100*(ask-bid)/((ask+bid)/2) if bid and ask and ask>=bid else None,
            oiContracts=oi if oi is not None and oi>=0 else None,fundingRate=number(x.fundingRate),
            markPrice=number(x.fairPrice,True),indexPrice=number(x.indexPrice,True))]
    if kind=='fundingRate':return [dict(base,kind='funding',fundingRate=number(x.rate),nextSettleAt=x.nextSettleTime*1000 if 10**9<=x.nextSettleTime<10**11 else None)]
    if kind in ('fairPrice','indexPrice'):return [dict(base,kind=kind,price=number(x.price,True))]
    return []
