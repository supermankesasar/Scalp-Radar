"""Offline, single-thread OFFICE experiment. No model is loaded by a scanner."""
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import shutil
import tempfile

from tools.office_archive import (DAY, FEATURES, H, HOLD_END, HOLD_START, M, SCHEMA, SOURCE,
                                  digest, encode, lines, tick_path)

PARAMS = dict(objective='binary',n_estimators=60,max_depth=3,num_leaves=7,min_child_samples=50,
              learning_rate=.05,reg_lambda=2.,n_jobs=1,verbosity=-1,random_state=2027)


def partition(decision,end,cal,test):
    if decision < HOLD_END+H and end >= HOLD_START:
        return None
    if decision < cal:
        return 'train' if end < cal else None
    if decision < test:
        return 'cal' if end < test else None
    return 'test'


def blocks(root):
    if not (root/'watermark.json').exists():
        return []
    end = json.loads((root/'watermark.json').read_text())['next']
    # The forward interval stays quarantined even after an audit. No implicit release by clock.
    start = max(end-30*DAY,HOLD_END+H)
    return [(t,p) for p in sorted(root.glob('????-??-??/block-*.json.gz'))
            if start <= (t:=int(p.name.split('-')[1].split('.')[0])) < end]


def samples(root,hour,manifest,counts):
    meta = next(lines(manifest))
    if (any(meta.get(k)!=v for k,v in SOURCE.items()) or meta['hour']!=hour or meta['holdout']
            or meta['features']!=FEATURES or meta['horizonMinutes']!=30 or meta['thresholdPct']!=3):
        raise ValueError('Incompatible source or quarantine')
    def verified(path):
        if digest(path)!=meta['hashes'][path.relative_to(root).as_posix()]:
            raise ValueError('Archive hash mismatch')
        return lines(path)
    labels = {}
    path = manifest.parent/f'labels-{hour}.json.gz'
    for r in verified(path):
        if r['decision']//M%30==0:
            labels[r['decision'],r['symbol']] = r
    for t in (hour,hour+30*M):
        path = tick_path(root,t)
        if path.relative_to(root).as_posix() not in meta['hashes']:
            counts['missing_ticks'] += 1
            continue
        data = verified(path)
        head = next(data)
        if head['at']!=t or any(head.get(k)!=v for k,v in SOURCE.items()):
            raise ValueError('Wrong decision identity')
        d = head['decision']
        for r in data:
            counts['sample'] += 1
            g = r['inputs']
            y = labels.get((d,r['symbol']))
            if not y or y['status']!='COMPLETE' or y['first']!=t+M or y['end']!=t+31*M:
                counts['incomplete']+=1
                continue
            if not r['fresh'] or not (t<=head['asof']<=d and g['known']<=head['asof'] and
                                      g['receipt']<=head['asof'] and 0<=d-g['quoteAt']<=10000):
                counts['stale']+=1
                continue
            x = [g.get(k) for k in FEATURES]
            if any(v is None or not math.isfinite(v) for v in x):
                counts['missing_inputs']+=1
                continue
            yield d,y['end'],x,(int(y['up']),int(y['down'])),(g.get('v1'),g.get('v2'))


def summarize(y,p):
    import numpy as np
    from sklearn.metrics import average_precision_score,roc_auc_score
    k = max(1,math.ceil(len(y)/10))
    hits = int(y[np.argsort(-p,kind='stable')[:k]].sum())
    return dict(n=len(y),positives=int(y.sum()),top=k,hits=hits,precision=hits/k,
                ap=float(average_precision_score(y,p)),auc=float(roc_auc_score(y,p)))


def fit(out,x,labels,base,parts):
    import numpy as np
    import lightgbm as lgb
    from sklearn.linear_model import LogisticRegression
    from threadpoolctl import threadpool_limits
    train,cal,test = [parts==name for name in ('train','cal','test')]
    report = {}
    def logit(p):
        p = np.clip(p,1e-6,1-1e-6)
        return np.log(p/(1-p)).reshape(-1,1)
    for name,y in [('any_move',labels.max(axis=1)),('up',labels[:,0]),('down',labels[:,1])]:
        if min(np.bincount(y[train],minlength=2))<100 or min(np.bincount(y[test],minlength=2))<20:
            return None
        with threadpool_limits(limits=1):
            model = lgb.LGBMClassifier(**PARAMS)
            model.fit(x[train],y[train],feature_name=FEATURES)
            raw = model.booster_.predict(x[test],num_threads=1)
            pred = raw
            result = dict(raw=summarize(y[test],raw),calibration=None,baselines={})
            if min(np.bincount(y[cal],minlength=2))>=20:
                held = model.booster_.predict(x[cal],num_threads=1)
                platt = LogisticRegression(solver='lbfgs').fit(logit(held),y[cal])
                pred = platt.predict_proba(logit(raw))[:,1]
                result['calibration'] = dict(method='Platt',slope=float(platt.coef_[0,0]),
                    intercept=float(platt.intercept_[0]),n=int(cal.sum()),positives=int(y[cal].sum()))
            result['brier'] = float(np.mean((pred-y[test])**2))
            result['rawBrier'] = float(np.mean((raw-y[test])**2))
            result['constantBrier'] = float(np.mean((y[train].mean()-y[test])**2))
            for key,v in [('ATR5_pct',x[test,0]),('V1',base[test,0]),('V2',base[test,1])]:
                if key!='ATR5_pct':
                    v = np.abs(v-50) if name=='any_move' else v if name=='up' else -v
                ok = np.isfinite(v)
                subset = y[test][ok]
                if len(subset)>50 and len(set(subset))==2:
                    result['baselines'][key]=dict(baseline=summarize(subset,v[ok]),model=summarize(subset,raw[ok]))
                else:
                    result['baselines'][key]=dict(n=len(subset),status='insufficient')
            model.booster_.save_model(str(out/(name+'.txt')))
            report[name]=result
    return report


def train(root):
    import numpy as np
    import lightgbm as lgb
    from tools.office_archive import lower_priority
    lower_priority()
    parts = blocks(root)
    if len(parts)<7*24:
        return 'WAIT: need seven days after holdout'
    if shutil.disk_usage(root).free<10*1024**3:
        raise OSError('Training disk reserve reached')
    models = root/'models'
    models.mkdir(exist_ok=True)
    last = max(models.glob('LGBM-*/report.json'),default=None)
    previous = json.loads(last.read_text())['end'] if last else 0
    end = parts[-1][0]+H
    if end-previous<DAY:
        return 'WAIT: no new day'
    cal,test = end-3*DAY,end-DAY
    new = 0
    counts = Counter()
    from array import array
    x,y,b,split = array('f'),array('b'),array('f'),[]
    sources = {}
    # One symbol per non-overlapping 30m anchor, including no-signal and no-move rows.
    for t,p in parts:
        sources[p.relative_to(root).as_posix()] = digest(p)
        for d,until,values,pair,baseline in samples(root,t,p,counts):
            part = partition(d,until,cal,test)
            if part:
                x.extend(values);y.extend(pair);b.extend([v if v is not None else float('nan') for v in baseline]);split.append(part)
                new += d>=previous
            else:
                counts['purged']+=1
    if new<5000 or any(split.count(k)<1000 for k in ('train','cal','test')):
        return 'WAIT: insufficient complete new anchors or split'
    fingerprint = dict(schema=SCHEMA,sources=sources,features=FEATURES,parameters=PARAMS,
        code=digest(Path(__file__)),library=lgb.__version__,archiveCode=digest(Path(__file__).with_name('office_archive.py')))
    version = 'LGBM-'+str(end)+'-'+hashlib.sha256(encode(fingerprint).encode()).hexdigest()[:12]
    with tempfile.TemporaryDirectory(dir=models) as tmp:
        out = Path(tmp)/'model'
        out.mkdir()
        report = fit(out,np.asarray(x).reshape(-1,len(FEATURES)),np.asarray(y).reshape(-1,2),
                     np.asarray(b).reshape(-1,2),np.array(split))
        if not report:
            return 'WAIT: insufficient class support'
        (out/'report.json').write_text(encode(dict(**fingerprint,version=version,end=end,cal=cal,test=test,
            counts=counts,splits=Counter(split),new=new,models=report,holdoutExcluded=[HOLD_START,HOLD_END+H],
            use='Offline movement labels only. No trade win rate or deployment.')))
        (out/'SHA256.txt').write_text(''.join(digest(p)+'  '+p.name+'\n' for p in sorted(out.iterdir())))
        out.rename(models/version)
    return version
