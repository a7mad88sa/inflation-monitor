import unittest, json
from monitor import change,monthshift,fred_parse,supply_parse,dispersion_parse,DATA
class TestMonitor(unittest.TestCase):
 def test_dates(self):self.assertEqual(monthshift('2026-01',-1),'2025-12');self.assertEqual(monthshift('2026-12',1),'2027-01')
 def test_growth(self):
  self.assertAlmostEqual(change({'2025-10':100,'2026-10':103},'2026-10',12),3)
  self.assertAlmostEqual(change({'2026-09':100,'2026-10':101},'2026-10',1,True),100*(1.01**12-1))
  self.assertIsNone(change({'2026-10':105},'2026-10',12))
 def test_fred(self):
  raw=('observation_date,PCEPILFE\n'+'\n'.join(f'2024-{i:02d}-01,{100+i}' for i in range(1,13))+'\n2025-01-01,113\n2025-02-01,.').encode()
  self.assertEqual(len(fred_parse(raw,'PCEPILFE')),13)
  with self.assertRaises(ValueError):fred_parse(raw.replace(b'PCEPILFE',b'UNKNOWN'),'PCEPILFE')
 def test_sf(self):
  s=supply_parse(b'Date,Supply-driven,Demand-driven,Ambiguous\n2026-10-01,1.3,1.2,0.8\n');self.assertEqual(s['supply']['2026-10'],1.3)
  with self.assertRaises(ValueError):supply_parse(b'A,B,C\n1,2,3\n')
 def test_dispersion(self):
  raw=b'<table><tr><th>Measures</th><th>10/26/2026</th></tr><tr><td>Median</td><td>3.2</td></tr><tr><td>Change in Inflation</td><td></td></tr><tr><td>Median</td><td>-0.1</td></tr><tr><td>Fraction of Items with Price Increases***</td><td>83.6</td></tr><tr><td>Fraction of Expenditures with Price Increases***</td><td>92.4</td></tr></table>'
  x=dispersion_parse(raw);self.assertEqual(x['diff_items']['2026-10'],83.6);self.assertEqual(x['median_accel']['2026-10'],-.1)
 def test_seed(self):
  d=json.loads(DATA.read_text());s=d['series'];self.assertAlmostEqual(s['file_1']['points']['2026-10'],3.26111);self.assertAlmostEqual(s['file_236']['points']['2026-10']+s['file_237']['points']['2026-10'],.257);self.assertNotIn('2025-10',s['IZ3344']['points']);self.assertGreater(len(d['categories']),100)
if __name__=='__main__':unittest.main()
