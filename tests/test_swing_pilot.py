import unittest,sqlite3,hashlib,tempfile,io,zipfile
from unittest.mock import Mock,patch
from pathlib import Path
from contextlib import closing
from datetime import datetime,timezone
import office_swing as pilot

class SwingSync(unittest.TestCase):
    def test_invalid_boundary(self):
        row=dict(timestamp=1,symbol='BTCUSDT',sumOpenInterest=10,sumOpenInterestValue=100)
        with self.assertRaises(ValueError):pilot.parity_rows([row],'BTCUSDT',0,pilot.DAY)
    @patch('office_swing.synchronize')
    def test_import_requires_checksum_and_parity_then_resume(self,sync):
        end=32*pilot.DAY
        client=Mock()
        raw=[dict(timestamp=end-pilot.DAY+i*4*pilot.HOUR,symbol='BTCUSDT',sumOpenInterest=10,sumOpenInterestValue=100) for i in range(6)]
        client.get.return_value=raw
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:
            rows=['create_time,symbol,sum_open_interest,sum_open_interest_value']
            for r in raw:
                stamp=datetime.fromtimestamp(r['timestamp']/1000,timezone.utc).strftime('%Y-%m-%d %H:%M:%S')
                rows.append(stamp+',BTCUSDT,10,100')
            z.writestr('test.csv','\n'.join(rows))
        archive=b.getvalue()
        fetch=Mock(side_effect=lambda k:hashlib.sha256(archive).hexdigest().encode() if k.endswith('CHECKSUM') else archive)
        stop=Mock();stop.is_set.return_value=False;stop.wait.return_value=False
        with tempfile.TemporaryDirectory() as d,closing(sqlite3.connect(':memory:')) as db:
            pilot.schema(db)
            def collect():return pilot.sync_symbol(Path(d),db,client,'BTCUSDT',end,stop,fetch)
            raw[3]['sumOpenInterest']=12
            self.assertEqual(collect()['rejectedDays'],1)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM swing_metrics_4h').fetchone()[0],0)
            raw[3]['sumOpenInterest']=10
            self.assertEqual(collect()['verifiedDays'],1)
            self.assertEqual(collect()['verifiedDays'],1)
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM swing_metrics_4h').fetchone()[0],6)
