"""Fixed, offline-only candidate comparison on pre-window technical snapshots.

This is a diagnostic experiment, not a new live engine or trading rule.
No thresholds are optimized or selected from the outcome data here.
"""
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal

from move_path import MINUTE, COST_PP

VERSION = 'precursor-fixed-v1'
RULES = ('R08_TAG', 'FLOW_ACTIVITY', 'IMPULSE_ACCEL', 'FLOW_REVERSAL')
NUMERIC = ('flow5','flow15','flow60','relVolume5m','volumeZ','atrRatio','rangeATR',
           'bodyATR','pct5m','atr5mPct')


def number(v):
    try:
        x=float(v)
        return x if math.isfinite(x) else None
    except (ValueError,TypeError,OverflowError):
        return None


def features(row):
    values=tuple(number(row.get(k)) for k in NUMERIC)
    try:
        tags=json.loads(row.get('researchCandidates') or 'null')
        sides=frozenset(t.get('direction') for t in tags if isinstance(t,dict) and t.get('id')=='R08_MULTI_CORE') if isinstance(tags,list) else None
    except (ValueError,TypeError):
        sides=None
    return values,sides


def decisions(snapshot,side):
    """True/False/None = selected, rejected, feature missing. Never impute."""
    x,tags=snapshot
    a=dict(zip(NUMERIC,x));s=1 if side=='UP' else -1
    def assess(keys,test):
        if any(a[k] is None for k in keys):return None
        return bool(test())
    def fresh():return abs(a['pct5m'])<=max(1.0,2.5*a['atr5mPct']) and a['atr5mPct']>0
    # Different hypotheses rather than a fit to the 5% labels. The shared
    # no-chase cap is the existing R08 rule; price/flow activity replaces the
    # explicit structure gate in the first two alternatives.
    return {
        'R08_TAG': None if tags is None else side in tags,
        'FLOW_ACTIVITY': assess(('flow5','flow15','relVolume5m','bodyATR','pct5m','atr5mPct'),
            lambda:fresh() and s*a['flow5']>=.10 and s*a['flow15']>=.10 and a['relVolume5m']>=1.5 and s*a['bodyATR']>=.30),
        'IMPULSE_ACCEL': assess(('flow5','flow15','atrRatio','rangeATR','bodyATR','pct5m','atr5mPct'),
            lambda:fresh() and s*a['flow5']>=.15 and s*(a['flow5']-a['flow15'])>=.10 and a['atrRatio']>=1.2 and a['rangeATR']>=1.5 and s*a['bodyATR']>=.60),
        'FLOW_REVERSAL': assess(('flow5','flow60','relVolume5m','bodyATR','pct5m','atr5mPct'),
            lambda:fresh() and s*a['flow60']<=-.05 and s*a['flow5']>=.20 and a['relVolume5m']>=1.2 and s*a['bodyATR']>=.30),
    }


class Study:
    def __init__(self,session_start=None,session_end=None):
        self.split=None
        if session_start is not None and session_end is not None:
            warm=session_start+15*MINUTE
            if session_end>warm:
                self.split=warm+2*(session_end-warm)//3
        self.stats=defaultdict(Counter)

    def add(self,snapshot,side,start,horizon,steady,first5,base,end):
        scopes=['rolling_fresh']
        if steady and self.split is not None:
            scopes.append('steady_all')
            if start+horizon*MINUTE-1<self.split:scopes.append('steady_early')
            elif start>=self.split:scopes.append('steady_later')
        net=(end/base-1)*Decimal(100)*(1 if side=='UP' else -1)-COST_PP
        for name,selected in decisions(snapshot,side).items():
            for scope in scopes:
                c=self.stats[scope,horizon,side,name]
                c['windows']+=1;c['opportunities']+=int(first5)
                if selected is None:
                    c['missingFeatures']+=1;c['missingOpportunities']+=int(first5)
                    continue
                c['eligible']+=1;c['eligibleOpportunities']+=int(first5)
                if not selected:continue
                c['alerts']+=1;c['hits']+=int(first5)
                c['positiveNet']+=int(net>0);c['netSum']+=float(net)

    def report(self):
        result=[]
        for (scope,horizon,side,name),c in sorted(self.stats.items()):
            result.append(dict(scope=scope,minutes=horizon,side=side,rule=name,
                **{k:int(c[k]) for k in ('windows','opportunities','missingFeatures','missingOpportunities','eligible','eligibleOpportunities','alerts','hits','positiveNet')},
                meanNetPct=round(c['netSum']/c['alerts'],6) if c['alerts'] else None))
        return dict(schema=VERSION,status='ok' if result else 'no_fresh_complete_focus_windows',splitMs=self.split,groups=result,
            notes=['Fixed hypotheses only, no optimization, no production signals. FOCUS complete windows with technical snapshot recorded strictly before open, no more than 8 minutes old.',
                   'R08_TAG uses recorded candidate tag, not dashboard alert. Each rule has its own known-feature denominator. Missing inputs are not a rejection.',
                   'Each direction is tested per disjoint window: first5 before adverse 3% is the label. Alerts are hypothetical at the window open; mean net = signed endpoint return minus 0.20 pp, no execution or exit model.',
                   'Early/later chronological parts of verified steady session are diagnostic, not independent validation. Windows crossing split are excluded from those parts; rolling may include multiple sessions. No promotion based on this report.'])
