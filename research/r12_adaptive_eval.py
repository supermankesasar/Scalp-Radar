"""Matched-coverage descriptive replay of R12 Adaptive exports, no fitted model.
Usage: python research/r12_adaptive_eval.py new-day.jsonl.gz [next-day.jsonl.gz]
Use disjoint export windows; duplicate adaptive rows are rejected within each symbol.
"""
import argparse,gzip,json
from collections import Counter,defaultdict

def comparisons(f,a,di):
    p=a['percentile'];sgn=1 if di=='UP' else -1
    def pair(name,old,new):
        return (name,old,new)
    def gt(v,k):return None if v is None else v>k
    def aligned(v,k):return None if v is None else sgn*v>k
    def directional(k):
        return None if p.get(k) is None else a['direction'].get(k)==di
    yield pair('VPIN',gt(f.get('vpin'),.60),gt(p.get('vpin'),.90))
    yield pair('OBI',aligned(f.get('weightedObiQuote'),.15),directional('weightedObiQuote'))
    yield pair('OFI',aligned(f.get('ofiNormalized'),.15),directional('ofiNormalized'))
    yield pair('KER14_vs_12',gt(a.get('ker14'),.55),gt(a.get('ker12'),.55))
    sp=f.get('spreadPct')
    yield pair('spread_cap',None if sp is None else sp<=.10,
               None if a['execution'] in ('UNKNOWN','WARMUP') or p.get('spreadPct') is None else a['execution']=='ELIGIBLE')
    if 'executionDual' in a:
        def eligible(k):
            value=a.get(k)
            return None if value in (None,'UNKNOWN','WARMUP') else value=='ELIGIBLE'
        yield pair('spread_floor',eligible('executionLegacy'),eligible('execution'))
        yield pair('spread_dual_vs_floor',eligible('execution'),eligible('executionDual'))

def evaluate(paths):
    results=defaultdict(Counter);coverage=Counter();last={}
    for path in paths:
        with gzip.open(path,'rt',encoding='utf-8') as stream:
            for line in stream:
                row=json.loads(line)
                if not row['version'].endswith(('+r12-adaptive-v1','+r12-adaptive-v2')):continue
                version=row['version']
                s=(row['exchange'],row['symbol'],version);cut=row['cutoff']
                if cut<=last.get(s,-1):raise ValueError('overlapping or unordered exports for '+str(s))
                last[s]=cut
                f=(row.get('sample') or {}).get('features') or {};a=f.get('adaptive')
                coverage['attempts']+=1
                if not a:continue
                coverage['adaptive']+=1
                for horizon,label in (row.get('labels') or {}).items():
                    coverage['label_'+horizon+'_'+label['state']]+=1
                    if label['state']!='OBSERVED':continue
                    for di,d in label['directions'].items():
                        for name,old,new in comparisons(f,a,di):
                            if old is None or new is None:continue
                            for target,outcome in d['targets'].items():
                                counts=results[(version,a['group'],di,horizon,target,name)]
                                counts['matched']+=1
                                counts['matched_first']+=int(outcome['first'])
                                for arm,passed in (('fixed',old),('adaptive',new)):
                                    if passed:
                                        counts[arm+'_selected']+=1
                                        counts[arm+'_touch']+=int(outcome['touch'])
                                        counts[arm+'_first']+=int(outcome['first'])
                                        counts[arm+'_ambiguous']+=int(outcome['ambiguous'])
    return {'coverage':dict(coverage),'comparisons':[dict(zip(('version','group','direction','horizon','target','comparison'),key),**value) for key,value in sorted(results.items())],
            'note':'Matched feature availability, NOT equal alert budget or independent trades. No calibration, cost, holdout, or edge claim.'}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('exports',nargs='+')
    print(json.dumps(evaluate(p.parse_args().exports),indent=2))
