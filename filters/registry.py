"""Legacy baseline and fixed comparisons. Editable 3+3 weights live in formulas.json."""
from types import MappingProxyType
from . import ema9_cross, ema21_pullback, scalp_v2, multifactor

BASE_VERSION = ('baseline-v05:trend-v05+ema15-v05+ema5-v05+macd-v05+rsi-v05+'
                'rvol-v05+vwap-v05+antifomo-v05')


def trend_points(c, sign):
    direction = 'BULLISH' if sign == 1 else 'BEARISH'
    return ((24 if c['trend1h'] == direction else 0)
            + (12 if c['trend4h'] == direction else 5 if c['trend4h'] == 'MIXED' else 0))


def baseline_points(c, sign):
    rsi, volume = c['rsi15'], c['rvol5']
    return {
        'trend': trend_points(c, sign),
        'ema15': 14 if sign * (c['close15'] - c['ema21_15']) > 0 else 0,
        'ema5': 11 if sign * (c['close5'] - c['ema21_5']) > 0 else 0,
        'macd': 10 if sign * c['macd5'] > 0 else 0,
        'rsi': 10 if (47 <= rsi <= 70 if sign == 1 else 30 <= rsi <= 53) else 0,
        'relative_volume': 11 if volume >= 1.1 else 6 if volume >= .85 else 0,
        'vwap': 8 if c['vwap'] is not None and sign * (c['close5'] - c['vwap']) > 0 else 0,
    }


def baseline_gate(c, sign):
    direction, opposite = ('BULLISH', 'BEARISH') if sign == 1 else ('BEARISH', 'BULLISH')
    return (c['trend1h'] == direction and c['trend4h'] != opposite
            and 0 <= sign * c['dist_ema15'] <= max(.75, 1.4 * c['atr_pct'])
            and -.4 <= sign * c['ret15'] <= max(.4, 1.3 * c['atr_pct']))


def vwap_distance(c, sign):
    v, atr_pct = c['vwap'], c['atr_pct']
    return None if not v or not atr_pct else sign * 100 * (c['close5']/v-1) / atr_pct


def volume_phase(r):
    return 'LOW' if r < .85 else 'NORMAL' if r < 1.1 else 'ELEVATED' if r < 1.5 else 'SPIKE'


def ema_direction(c):
    price, average, old = c['close1h'], c['ema21_1h'], c['ema21_1h_prev6']
    return 'BULLISH' if price > average > old else 'BEARISH' if price < average < old else 'MIXED'


def evaluate(values, shadow=False):
    c = MappingProxyType(dict(values))
    details = {}
    tags = []
    v2 = {}
    r08 = {}
    for sign, key in ((1, 'UP'), (-1, 'DOWN')):
        contributions = baseline_points(c, sign)
        score = sum(contributions.values())
        potential = score >= 68 and baseline_gate(c, sign)
        details[key] = {'score': score, 'potential': potential, 'contributions': contributions}
        if potential:
            tags.append({'id':'BASELINE', 'version':BASE_VERSION, 'direction':key, 'score':score})
        v2[key] = scalp_v2.evaluate(c, sign)
        r08[key] = multifactor.evaluate(c, sign)
        if not shadow:
            continue
        for name in r08[key]['tags']:
            tags.append({'id':name,'version':multifactor.VERSION,'direction':key,
                         'score':r08[key]['full'] if name=='R08_MULTI_FULL' else r08[key]['core'] if name=='R08_MULTI_CORE' else None})
        for name in scalp_v2.challengers(c, sign):
            tags.append({'id':name,'version':'ema-cross-sync5-v1','direction':key,'score':None})
        if v2[key]['potential']:
            tags.append({'id':'SCALP_V2','version':scalp_v2.VERSION,'direction':key,'score':v2[key]['score']})
        # Independent timing hypotheses. Neither depends on the other.
        for module, name in ((ema9_cross,'EMA9_CROSS'), (ema21_pullback,'EMA21_PULLBACK')):
            if module.detect(c, sign):
                tags.append({'id':name,'version':module.VERSION,'direction':key,'score':None})
        # Replace only 1h regime; all other baseline gates/weights remain unchanged.
        alt = MappingProxyType(dict(c, trend1h=ema_direction(c)))
        alt_score = score - contributions['trend'] + trend_points(alt, sign)
        if alt_score >= 68 and baseline_gate(alt, sign):
            tags.append({'id':'TREND1H_EMA21','version':'trend1h-ema21-v1|'+BASE_VERSION,'direction':key,'score':alt_score})
    return {'baseline':details, 'v2':v2, 'r08':r08, 'candidates':tags, 'volumePhase':volume_phase(c['rvol5']),
            'vwapDistanceATR':{k:vwap_distance(c,s) for s,k in ((1,'UP'),(-1,'DOWN'))}}
