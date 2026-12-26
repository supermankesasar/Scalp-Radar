
import csv
import io
import json
import unittest
import zipfile
from decimal import Decimal

from missed_moves import audit_packet, census, first_touch

M = 60_000


class MissedMoves(unittest.TestCase):
    def test_touch_order(self):
        d = lambda row: tuple(map(Decimal,row))
        self.assertEqual(first_touch([d(('100','105','97','100'))],'UP'),(0,0))
        self.assertEqual(first_touch([d(('100','103','100','100')),
                                      d(('100','100','95','95'))],'DOWN'),(1,0))

    def test_complete_windows_and_before_touch(self):
        start = 60*M
        freeze = start+15*M
        buffer = io.BytesIO()
        sections = {}
        with zipfile.ZipFile(buffer,'w') as z:
            def add(key, data):
                file = key+'.csv'
                s = io.StringIO()
                writer = csv.DictWriter(s,fieldnames=list(data[0]))
                writer.writeheader(); writer.writerows(data)
                z.writestr(file,s.getvalue())
                sections[key]=dict(file=file,status='ok',invalid=0)
            candles = []
            for i in range(14,-1,-1):
                for sym in ('A','B','C','D','E'):
                    if sym=='D' and i==4:
                        continue
                    high,low,close=100,100,100
                    if i==3:
                        high,low,close = {'A':(105,100,101),'B':(100,95,99),
                            'C':(105,97,101),'D':(105,100,105),'E':(105,100,101)}[sym]
                    t=start+i*M
                    candles.append(dict(symbol=sym,openMs=t,closeMs=t+M-1,receivedMs=t+M,
                                        open=100,high=high,low=low,close=close))
            add('candles_1m',candles)
            add('technical',[dict(symbol=sym,recordedMs=start-1000 if sym!='E' else start+1000,
                                  closeMs=start-M-1,contractType='PERPETUAL',underlyingType='COIN',
                                  promotionReasons='{"UP":"NO_SETUP"}') for sym in ('A','B','C','D','E')])
            add('events',[dict(symbol='A',direction='UP',filter_id='R08_MULTI_CORE',started_at=start+3*M),
                          dict(symbol='B',direction='DOWN',filter_id='R08_MULTI_CORE',started_at=start-1)])
            add('r12',[dict(symbol='A',direction='UP',decision=start+2*M,id=1,horizon=h) for h in (5,15)])
            z.writestr('manifest.json',json.dumps({'runtimeSnapshot':dict(matchingProcessStart=True,
                sessionStartMs=start-15*M,lastScanMs=freeze,commit='test')}))
            add('formula',[{'meanNetPct':'-0.2'}])
        with zipfile.ZipFile(buffer) as z:
            result = census(z,sections,freeze)
            groups = {(r['scope'],r['group'],r['minutes']):r for r in result['groups']}
            self.assertEqual(result['status'],'ok')
            g = groups['rolling_24h','FOCUS',15]
            self.assertEqual((g['complete'],g['incomplete'],g['touch5'],g['first5'],g['tie5']),(3,1,3,2,1))
            self.assertEqual((g['r08_before_window'],g['r08_missed'],g['r12_during_before_touch']),(1,1,1))
            self.assertEqual(g['r08MissedSnapshotReasons'],{'NO_SETUP':1})
            self.assertEqual(groups['steady_session','FOCUS',15]['first5'],2)
            self.assertEqual(groups['rolling_24h','UNKNOWN',15]['r08MissedSnapshotReasons'],{'NO_PRIOR_SNAPSHOT':1})
            self.assertEqual(groups['rolling_24h','FOCUS',30]['pending'],4)
            detail={'formulaAudit':{'file':'formula.csv'}}
            self.assertEqual(audit_packet(z,detail,result)['formulaAudit'],[{'meanNetPct':'-0.2'}])
            sections['r12']['status']='size_limit'
            self.assertEqual(census(z,sections,freeze)['status'],'partial_sources')
