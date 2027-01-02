"""Offline sealed-block audit. No production databases or model training."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from tools import paper_export as view, office_archive as a


class AuditTests(unittest.TestCase):
    def test_direction_not_outcome(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            t=a.HOLD_END+2*a.H
            now=t+3*a.H
            folder=root/a.day(t)
            episodes=[]
            labels=[]
            for i,(side,hi,lo) in enumerate([('LONG',104,99),('SHORT',104,96),('PANTAU',101,96),
                                               ('SHORT',101,99),('LONG',101,96),('LONG',104,99)]):
                symbol=f'COIN{i}USDT'
                episodes.append(dict(symbol=symbol,decision=t,code='B',version='B-01',market='futures',
                                     state='SL_FIRST',plan=dict(state=side)))
                bars={t+j*a.M:(100,hi,lo,100) for j in range(1,31)}
                labels.append(dict(symbol=symbol,decision=t+(i==5),**a.movement(t,bars)))
            hashes={}
            for name,items in [('episodes',episodes),('labels',labels)]:
                path=folder/f'{name}-{t}.json.gz'
                a.atomic(path,items)
                hashes[path.relative_to(root).as_posix()]=a.digest(path)
            a.atomic(folder/f'block-{t}.json.gz',[dict(**a.SOURCE,hour=t,thresholdPct=3,horizonMinutes=30,sealed=now,hashes=hashes)])
            (root/'watermark.json').write_text(json.dumps(dict(next=t+a.H)))
            data=view.calibration(root,dict(sort='symbol'),now)
            self.assertEqual(data['rows'][0]['venue'],'Binance')
            self.assertIsNone(data['rows'][0]['score'])
            self.assertEqual([r['actual'] for r in data['rows']],['UP','BOTH','DOWN','NO_MOVE','DOWN','MISSING'])
            self.assertEqual([r['correct'] for r in data['rows']],[True,None,None,False,False,None])
            self.assertEqual((data['complete'],data['assessed'],data['correct']),(5,3,1))
            q=dict(date=a.day(t),hour='12',formula='B-01',direction='LONG',symbol='coin0')
            self.assertEqual(view.calibration(root,q,now)['matched'],1)
            self.assertFalse(view.calibration(None,{},now)['available'])
            path.write_bytes(b'tamper')
            with self.assertRaises(ValueError):view.calibration(root,{},now)

    def test_data_csv_read_only_and_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            h=SimpleNamespace(path=Path(tmp)/'test.sqlite3')
            p=SimpleNamespace(ephemeral=False,main={'futures':'B'})
            db=sqlite3.connect(h.path)
            db.execute('CREATE TABLE paper_events(id TEXT PRIMARY KEY,decision INTEGER,payload TEXT)')
            event=dict(symbol='BTCUSDT',market='futures',decision=a.HOLD_END,plan=dict(state='SHORT',score=77),
                       code='B',version='v1',state='WAIT_ENTRY',secret='never',experiment=False)
            db.execute('INSERT INTO paper_events VALUES(?,?,?)',('one',a.HOLD_END,json.dumps(event)))
            older=dict(event,decision=a.HOLD_END-8*view.HOUR,state='OPEN',outcomePolicy='first-touch-v1',
                       entry=100,entryAt=a.HOLD_END-8*view.HOUR,step=view.M,
                       lastBar=a.HOLD_END-view.M,tp1=dict(price=103,at=a.HOLD_END-view.HOUR,bar=a.HOLD_END-view.HOUR-view.M),
                       follow=dict(state='OPEN',target=107,invalidation=101))
            db.execute('INSERT INTO paper_events VALUES(?,?,?)',('two',older['decision'],json.dumps(older)))
            db.commit()
            db.close()
            digest=a.digest(h.path)
            rows=view.data_rows(h,p,'futures',None,None,a.HOLD_END,1)
            self.assertIsNone(rows[0]['entry'])
            self.assertEqual(len(rows),2)
            self.assertEqual((rows[1]['tp1Price'],rows[1]['continuationState'],rows[1]['continuationTP']),(103,'OPEN',107))
            csv=view.csv_bytes(rows,view.DATA_FIELDS)
            self.assertIn(b'BTCUSDT',csv)
            self.assertNotIn(b'never',csv)
            self.assertEqual(view.data_rows(h,p,'experimental',None,None,a.HOLD_END,1),[])
            self.assertEqual(a.digest(h.path),digest)
