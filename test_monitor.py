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
 def test_official_public(self):
  d=json.loads(DATA.read_text());self.assertFalse(any(k.startswith('file_') for k in d['series']))
 def test_month_format(self):
  from monitor import monthparse
  self.assertEqual(monthparse('2026m1'),'2026-01')
  self.assertIsNone(monthparse('2026m13'))
 def test_detail(self):
  from monitor import official_detail_parse
  reg=b'%SeriesCode,SeriesLabel,TableId:LineNo\nP,Computer software and accessories,U20404:50\nE,Computer software and accessories,U20405:50\nQ,Personal computers/tablets and peripheral equipment,U20404:49\nF,Personal computers/tablets and peripheral equipment,U20405:49\nDPCCRC,PCE excluding food and energy,U20405:380\n'
  rows=['%SeriesCode,Period,Value']
  for y in (2024,2025):
   for m in range(1,13):
    for code,v in [('P',100 if y==2024 else 110),('E',10),('Q',100),('F',5),('DPCCRC',100)]:
     rows.append(f'{code},{y}M{m:02d},{v}')
  out=official_detail_parse(reg,('\n'.join(rows)).encode())
  import math
  self.assertAlmostEqual(out['bea_software_contrib']['points']['2025-01'],10*math.log(1.1))
  self.assertEqual(out['bea_computers_contrib']['points']['2025-01'],0)
 def test_macro_missing(self):
  import research
  self.assertIsNone(research.grow({},'absent','2026-01'))
  self.assertIsNone(research.calc({},['a','b'],'2026-01',lambda a,b:a-b))
  self.assertEqual(research.backtests({'series':{}}),[])
 def test_completed_month(self):
  import research
  raw='observation_date,NFCI\n'+'\n'.join(f'2024-{m:02d}-{day:02d},{day}' for m in range(1,13) for day in (1,8,15,22))+'\n2025-01-01,1\n2025-01-08,2\n2025-01-15,3'
  x=research.completed_month_parse(raw.encode(),'NFCI')
  self.assertEqual(x['2024-01'],11.5)
  self.assertEqual(x['2025-01'],2)
 def test_fractional_trim(self):
  import panel
  self.assertAlmostEqual(panel.trim([(-5,1),(1,8),(9,1)],.1,.1),1)
  self.assertAlmostEqual(panel.trim([(0,1),(10,1)],.25,0),20/3)
 def test_fiscal(self):
  import research
  s={'GDP':{'points':{'2026-07':30000}},'WRESBAL':{'points':{'2026-07':3000000,'2026-08':3000000,'2026-09':3000000}}}
  self.assertAlmostEqual(research.quarter_reserves(s,'2026-07'),10)
  self.assertIsNone(research.quarter_reserves(s,'2026-08'))
if __name__=='__main__':unittest.main()
