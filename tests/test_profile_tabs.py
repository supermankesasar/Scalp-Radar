"""Scalping-only UI contract after user-requested removal of three profile tabs."""
import shutil,subprocess,unittest
from pathlib import Path
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[1]
class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.nodes={};self.categories=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if 'id' in a:self.nodes[a['id']]=(tag,a)
        if 'data-category' in a:self.categories.append(a['data-category'])

class ProfileTabsTests(unittest.TestCase):
    def test_scalping_only_preserves_existing_views(self):
        page=Page();page.feed((ROOT/'index.html').read_text(encoding='utf-8'))
        nodes=page.nodes
        self.assertIn('scalpingPanel',nodes)
        self.assertNotIn('hidden',nodes['scalpingPanel'][1])
        for name in ('profileScalping','profileSwing','profileMajors','profileMoney','swingPanel','majorsPanel','moneyPanel'):
            self.assertNotIn(name,nodes)
        for name in ('refresh','rows','search','sort','mode','turnover','minDisplay','topLiveCards','historyRows','historyFilter','detail','liveMovers','movers'):
            self.assertIn(name,nodes)
        self.assertCountEqual(page.categories,['POTENSI_NAIK','SUDAH_NAIK','POTENSI_TURUN','SUDAH_TURUN'])
        js=(ROOT/'ui.js').read_text(encoding='utf-8')
        for obsolete in ('initProfiles','selectProfile','pollMajors','pollMoney','/api/majors','moneySource'):
            self.assertNotIn(obsolete,js)
    @unittest.skipUnless(shutil.which('node'),'Node.js not installed')
    def test_type_badges_from_metadata_not_ticker_spelling(self):
        js=(ROOT/'ui.js').read_text(encoding='utf-8')
        classifier=js[js.index('function assetType('):js.index('function assetTag(')]
        script="const assert=require('node:assert/strict');\n"+classifier+"""
assert.equal(assetType({underlyingType:'COIN',contractType:'PERPETUAL'})[0],'CRYPTO');
assert.equal(assetType({underlyingType:'EQUITY',contractType:'TRADIFI_PERPETUAL'})[0],'SAHAM/ETF');
assert.equal(assetType({underlyingType:'COMMODITY',contractType:'TRADIFI_PERPETUAL'})[0],'KOMODITAS');
assert.equal(assetType({symbol:'TSLAUSDT'})[0],'TIPE ?');
assert.equal(assetType({underlyingType:'KR_EQUITY'})[0],'SAHAM/ETF');
"""
        subprocess.run(['node','-e',script],check=True,timeout=10)
if __name__=='__main__':unittest.main()
