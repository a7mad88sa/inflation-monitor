"""US inflation monitor. Local-first; no imputation or mixed-vintage joins."""
import research
import macro_v4
import panel
import zipfile
import argparse, csv, io, json, math, re, os, datetime as dt, concurrent.futures as cf
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.parse import urlencode
ROOT=Path(__file__).resolve().parent; SITE=ROOT/'site'; DATA=SITE/'data.json'; RAW=ROOT/'archive'
SF='https://www.frbsf.org/research-and-insights/data-and-indicators/'
DISP=SF+'pce-personal-consumption-expenditure-price-index-pcepi/'
SUP=SF+'supply-and-demand-driven-pce-inflation/'
# kind: level -> exact percent changes; rate -> published YoY; nsa -> YoY only; flow -> SA nominal flow
SPECS={}
def add(id,label,kind,group,agency): SPECS[id]=dict(label=label,kind=kind,group=group,agency=agency,url='https://fred.stlouisfed.org/series/'+id)
for x in [('PCEPI','التضخم العام','level','inflation','BEA'),('PCEPILFE','التضخم الأساسي','level','inflation','BEA'),('PCETRIM12M159SFRBDAL','التضخم المقصوص','rate','inflation','Dallas Fed'),('PCETRIM6M680SFRBDAL','المقصوص: 6 أشهر سنوياً','rate6','inflation','Dallas Fed'),('MPCEI02FRBCLE','التضخم الوسيط','rate','inflation','Cleveland Fed'),('DGDSRG3M086SBEA','أسعار السلع','level','price','BEA'),('DDURRG3M086SBEA','أسعار السلع المعمرة','level','price','BEA'),('DNDGRG3M086SBEA','أسعار السلع غير المعمرة','level','price','BEA'),('DSERRG3M086SBEA','أسعار الخدمات','level','price','BEA'),('DPCERA3M086SBEA','الاستهلاك الحقيقي','level','quantity','BEA'),('DGDSRA3M086SBEA','الاستهلاك الحقيقي للسلع','level','quantity','BEA'),('DDURRA3M086SBEA','الاستهلاك الحقيقي للمعمرة','level','quantity','BEA'),('DNDGRA3M086SBEA','الاستهلاك الحقيقي لغير المعمرة','level','quantity','BEA'),('DSERRA3M086SBEA','الاستهلاك الحقيقي للخدمات','level','quantity','BEA'),('PPIFIS','أسعار المنتجين: الطلب النهائي (SA)','level','cost','BLS'),('PPIFID','أسعار المنتجين: الطلب النهائي (NSA)','nsa','cost','BLS'),('IREXFUELS','أسعار الواردات باستثناء الوقود','nsa','cost','BLS'),('IR2','أسعار واردات السلع الرأسمالية','nsa','cost','BLS'),('IR4','أسعار واردات السلع الاستهلاكية دون السيارات','nsa','cost','BLS'),('IZ3344','أسعار واردات أشباه الموصلات والمكونات','nsa','tech','BLS'),('BOPGIMP','واردات السلع: ميزان المدفوعات','flow','trade','BEA / Census'),('BOPGEXP','صادرات السلع: ميزان المدفوعات','flow','trade','BEA / Census')]: add(*x)
add('IA001260M','الخدمات باستثناء الإسكان والطاقة (Supercore)','level','inflation','BEA')
add("DPCXRG3M086SBEA","التضخم الأساسي السوقي","level","regime","BEA")
add("UNRATE","البطالة","rate","labor","BLS")
add("UNEMPLOY","عدد العاطلين (ألف)","level","labor","BLS")
add("JTSJOL","الشواغر (ألف)","level","labor","BLS")
add("CES0500000003","متوسط الأجر بالساعة","level","labor","BLS")
add("PAYEMS","الوظائف غير الزراعية (ألف)","level","labor","BLS")
add("SAHMREALTIME","قاعدة Sahm الآنية","rate","labor","Federal Reserve / Sahm")
add("PSAVERT","معدل الادخار الشخصي","rate","demand_macro","BEA")
add("DSPIC96","الدخل الحقيقي المتاح","level","demand_macro","BEA")
add("FEDFUNDS","الفائدة الفيدرالية الفعلية","rate","financial","Federal Reserve")
add("GS10","عائد الخزانة 10 سنوات","rate","financial","Federal Reserve")
add("GS2","عائد الخزانة سنتان","rate","financial","Federal Reserve")
add("TB3MS","عائد أذون 3 أشهر","rate","financial","Federal Reserve")
add("T10YIEM","تعادل التضخم 10 سنوات","rate","financial","Federal Reserve")
add("T5YIFRM","تعادل التضخم 5y5y","rate","financial","Federal Reserve")
add("PCU33443344","أسعار منتجي الشرائح والمكونات","nsa","ai","BLS")
add("CUSR0000SEHF01","أسعار الكهرباء للمستهلك","level","ai","BLS")
add("PCU523940523940","أسعار منتجي خدمات إدارة المحافظ والاستشارات","nsa","regime","BLS")
add("ULCNFB","تكلفة وحدة العمل (فصلي)","level","productivity","BLS")
add("OPHNFB","إنتاجية ساعة العمل (فصلي)","level","productivity","BLS")
add("NFCI","مؤشر الظروف المالية (متوسط شهر مكتمل)","rate","financial","Chicago Fed")
add("WRESBAL","احتياطيات المصارف (متوسط شهر مكتمل، مليون دولار)","level","liquidity","Federal Reserve")
add("RRPONTSYD","الريبو العكسي لليلة (متوسط شهر مكتمل، مليار دولار)","rate","liquidity","Federal Reserve")
add("B235RC1Q027SBEA","إيرادات الرسوم الجمركية (فصلي، مليار دولار SAAR)","level","fiscal","BEA")
add("A255RC1Q027SBEA","واردات السلع (فصلي، مليار دولار SAAR)","level","fiscal","BEA")
add("GDP","الناتج الاسمي (فصلي، مليار دولار SAAR)","level","fiscal","BEA")
add("A091RC1Q027SBEA","مدفوعات فوائد الحكومة الفيدرالية (فصلي، مليار دولار SAAR)","level","fiscal","BEA")
add("GFDEBTN","إجمالي الدين العام الفيدرالي (فصلي، مليون دولار)","level","fiscal","US Treasury")
add("MTSDS133FMS","الفائض/العجز الفيدرالي الشهري (مليون دولار NSA)","number","fiscal","US Treasury")
add("HQMCB10YRP","عائد سندات الشركات عالية الجودة 10 سنوات (Par)","rate","credit","US Treasury")
add("HQMCB30YRP","عائد سندات الشركات عالية الجودة 30 سنة (Par)","rate","credit","US Treasury")
add("MCOILWTICO","خام WTI متوسط شهري","level","cost","EIA")
add("TWEXBGSMTH","مؤشر الدولار الواسع الشهري","level","cost","Federal Reserve")
PAIRS=[('الإجمالي','PCEPI','DPCERA3M086SBEA'),('السلع','DGDSRG3M086SBEA','DGDSRA3M086SBEA'),('المعمرة','DDURRG3M086SBEA','DDURRA3M086SBEA'),('غير المعمرة','DNDGRG3M086SBEA','DNDGRA3M086SBEA'),('الخدمات','DSERRG3M086SBEA','DSERRA3M086SBEA')]
def now(): return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
def monthshift(m,n):
 y,k=map(int,m.split('-')); i=y*12+k-1+n; return f'{i//12:04d}-{i%12+1:02d}'
def num(x):
 try:
  v=float(str(x).replace(',','')); return v if math.isfinite(v) else None
 except (TypeError,ValueError): return None
def change(s,m,n,annual=False):
 a,b=s.get(m),s.get(monthshift(m,-n));
 if a is None or b is None or b<=0 or a<=0:return None
 return 100*((a/b)**(12/n if annual else 1)-1)
def get(url):
 with urlopen(Request(url,headers={'User-Agent':'InflationResearchMonitor/1.0'}),timeout=25) as r: return r.read()
def fred_parse(raw,id):
 rd=csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))); fields=rd.fieldnames or []
 date=next((x for x in fields if x.lower() in ('date','observation_date')),None)
 if date is None or id not in fields: raise ValueError('CSV schema mismatch')
 out={}
 for r in rd:
  d=r[date][:7]; v=num(r[id]);
  if re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',d) and d<=dt.date.today().isoformat()[:7] and v is not None:
   if d in out: raise ValueError('duplicate month')
   out[d]=v
 if len(out)<13: raise ValueError('insufficient history')
 if SPECS[id]['kind'] in ('level','nsa','flow') and any(v<=0 for v in out.values()): raise ValueError('nonpositive level')
 return out

def fetch_fred(id):
 raw=get('https://fred.stlouisfed.org/graph/fredgraph.csv?'+urlencode({'id':id}));return (research.completed_month_parse(raw,id) if id in ('NFCI','WRESBAL','RRPONTSYD') else fred_parse(raw,id)),raw

def archive(tag,raw,stamp):
 p=RAW/stamp; p.mkdir(parents=True,exist_ok=True); (p/tag).write_bytes(raw)

def monthparse(x):
 s=str(x).strip()
 match=re.fullmatch(r'(\d{4})[mM](0?[1-9]|1[0-2])',s)
 if match:return f'{int(match[1]):04d}-{int(match[2]):02d}'
 for f in ('%Y-%m-%d','%Y-%m','%m/%d/%Y','%m/%d/%y','%b-%y','%b %Y','%B %Y','%m/%Y','%Y-%m-%d %H:%M:%S'):
  try:return dt.datetime.strptime(s,f).strftime('%Y-%m')
  except ValueError: pass
 return None

def dispersion_parse(raw):
 import pandas as pd
 out={}; names={'Fraction of Items with Price Increases':'diff_items','Fraction of Expenditures with Price Increases':'diff_weight','25th Percentile':'p25','75th Percentile':'p75','90th Percentile':'p90'}
 for tab in pd.read_html(io.BytesIO(raw)):
  cols=list(tab.columns)
  if len(cols)<2:continue
  dates=[monthparse(c[-1] if isinstance(c,tuple) else c) for c in cols[1:]]
  if not any(dates):continue
  section='distribution'
  for row in tab.itertuples(index=False,name=None):
   label=str(row[0]).strip(); low=label.lower()
   if 'change in inflation' in low:section='accel';continue
   if 'dispersion of inflation' in low:section='disp';continue
   key=next((v for k,v in names.items() if label.startswith(k)),None)
   if label.startswith('Median'):key='median_accel' if section=='accel' else 'median_distribution'
   if section=='accel' and key in ('p25','p75','p90'):continue
   if key:
    for d,x in zip(dates,row[1:]):
     v=num(x)
     if d and v is not None:out.setdefault(key,{})[d]=v
 if 'diff_items' not in out or 'diff_weight' not in out:raise ValueError('SF Fed table schema changed')
 return out

def supply_parse(raw):
 # Accept named chart columns only; never infer by position.
 rd=csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))); cols=rd.fieldnames or []
 def col(pattern):return next((c for c in cols if re.search(pattern,c,re.I)),None)
 d=col(r'date|month|period|^time$|^observation'); s=col(r'supply'); q=col(r'demand'); a=col(r'ambig|uncertain')
 if not all((d,s,q,a)) or len({d,s,q,a})!=4:raise ValueError('SF chart headers require review: '+str(cols))
 out={k:{} for k in ('supply','demand','ambiguous')}
 for r in rd:
  m=monthparse(r[d]); vals=[num(r[c]) for c in (s,q,a)]
  if m and all(v is not None for v in vals):
   for k,v in zip(out,vals):out[k][m]=v
 if not out['supply']:raise ValueError('no valid SF observations')
 return out


# Optional detailed official BEA tables; API key is never stored or sent to the browser.
BEA_LABELS={'computer software and accessories':'software','personal computers and peripheral equipment':'computers','recreational goods and vehicles':'recreation'}
def bea_detail(key,table):
 url='https://apps.bea.gov/api/data/?'+urlencode({'UserID':key,'method':'GetData','datasetname':'NIUnderlyingDetail','TableName':table,'Frequency':'M','Year':'ALL','ResultFormat':'JSON'})
 raw=get(url); obj=json.loads(raw); rows=obj['BEAAPI']['Results']['Data']; out={}
 for r in rows:
  match=BEA_LABELS.get(str(r.get('LineDescription','')).strip().lower()); t=re.fullmatch(r'(\d{4})M(\d{2})',str(r.get('TimePeriod',''))); v=num(r.get('DataValue'))
  if match and t and v is not None and v>0:out.setdefault(match,{})[t[1]+'-'+t[2]]=v
 if not out:raise ValueError('no matched BEA detailed rows')
 return out,raw


# Official monthly BEA flat files, no API key. Join by register code, not by row order.
BEA_FLAT='https://apps.bea.gov/national/Release/TXT/'
DETAIL_NAMES={
 'software':('computer software and accessories',),
 'computers':('personal computers/tablets and peripheral equipment','personal computers and peripheral equipment'),
 'portfolio':('portfolio management and investment advice services','portfolio management and investment advice'),
 'newspapers':('newspapers and periodicals',),
 'airfare':('air transportation','airline fares'),
 'prescriptions':('prescription drugs','prescription medications'),
 'hotels':('hotels and motels','hotels and motels including lodging for students'),
 'games':('games toys and hobbies','games, toys, and hobbies'),
}
def norm_label(s):
 return re.sub(r'[^a-z0-9]+',' ',str(s).lower()).strip()
def flat_rows(raw):
 return csv.DictReader(io.StringIO(raw.decode('utf-8-sig',errors='strict')))
def official_detail_parse(register,monthly):
 by_table={k:{} for k in ('U20404','U20405','U20403')}
 for r in flat_rows(register):
  code=r.get('%SeriesCode','').strip(); label=r.get('SeriesLabel','').strip()
  for token in r.get('TableId:LineNo','').split('|'):
   t,sep,line=token.strip().partition(':')
   if t in by_table and line.strip().isdigit() and code and label:
    n=int(line); by_table[t].setdefault(n,[]).append((code,label))
 def pick(table,aliases):
  a={norm_label(x) for x in aliases}; matches=[]
  for n,rows in by_table[table].items():
   for code,label in rows:
    if norm_label(label) in a:matches.append((n,code,label))
  unique=list(dict.fromkeys(matches))
  return unique[0] if len(unique)==1 else None
 selected={}
 for key,aliases in DETAIL_NAMES.items():
  p=pick('U20404',aliases); e=pick('U20405',aliases); q=pick('U20403',aliases)
  if p and e and p[0]==e[0]:
   selected[key]=(p,e,q if q and q[0]==p[0] else None)
 core=pick('U20405',('PCE excluding food and energy','personal consumption expenditures excluding food and energy'))
 if not core:
  matches=[(n,c,l) for n,rows in by_table['U20405'].items() for c,l in rows if c=='DPCCRC']
  if len(matches)==1:core=matches[0]
 if not core or not all(k in selected for k in ('software','computers')):
  raise ValueError('BEA register mapping incomplete; inspect SeriesLabel and table membership')
 wanted={core[1]}|{x[1] for trio in selected.values() for x in trio if x}
 points={c:{} for c in wanted}
 for r in flat_rows(monthly):
  code=r.get('%SeriesCode','').strip()
  if code not in points:continue
  m=monthparse(r.get('Period','')); v=num(r.get('Value'))
  if m and m<=dt.date.today().isoformat()[:7] and v is not None and v>0:
   if m in points[code] and points[code][m]!=v:raise ValueError('duplicate BEA observation')
   points[code][m]=v
 denom=points[core[1]]
 if len(denom)<13:raise ValueError('insufficient core nominal expenditure history')
 result={}
 def meta(label,kind,p,code,table):
  return dict(label=label,kind=kind,group='official_detail',agency='BEA / calculated' if kind in ('pp','share') else 'BEA',url=BEA_FLAT,points=p,code=code,table=table)
 for key,(p,e,q) in selected.items():
  price,exp=points[p[1]],points[e[1]]
  if len(price)<13 or len(exp)<13:continue
  # Bilateral average of current and year-ago nominal core shares times log price change.
  # An explicitly approximate, non-additive contribution; not an official Fisher decomposition.
  weights={m:100*v/denom[m] for m,v in exp.items() if m in denom and v<=denom[m]}
  contributions={}
  for m,w in weights.items():
   lag=monthshift(m,-12)
   if lag in weights and m in price and lag in price:
    contributions[m]=(w+weights[lag])/2*math.log(price[m]/price[lag])
  result['bea_'+key+'_price']=meta(p[2],'level',price,p[1],'2.4.4U')
  result['bea_'+key+'_nominal']=meta(e[2],'flow',exp,e[1],'2.4.5U')
  result['bea_'+key+'_weight']=meta(p[2],'share',weights,e[1],'2.4.5U')
  result['bea_'+key+'_contrib']=meta(p[2],'pp',contributions,p[1],'2.4.4U + 2.4.5U')
  if q and len(points[q[1]])>=13:
   result['bea_'+key+'_qty']=meta(q[2],'level',points[q[1]],q[1],'2.4.3U')
  else:
   # Expenditure divided by own price index, a volume proxy, not a published chained-dollar level.
   result['bea_'+key+'_qty']=meta(p[2]+' (nominal/price volume proxy)','level',{m:100*v/price[m] for m,v in exp.items() if m in price},e[1]+' / '+p[1],'2.4.5U / 2.4.4U')
 for k in ('software','computers'):
  if len(result.get('bea_'+k+'_contrib',{}).get('points',{}))<12:raise ValueError('required technology contribution missing')
 return result
def clean_public(data):
 # Do not distribute proprietary workbook observations or frozen snapshots.
 for k in list(data['series']):
  if k.startswith('file_') or k.startswith('stl_') or k=='ppi_yoy_published':del data['series'][k]
 for k in list(data.get('status',{})):
  if k.startswith('file_') or k.startswith('stl_') or k in ('ppi_yoy_published','U20403','U20404'):del data['status'][k]
 data['series'].pop('PP001260M',None);data.get('status',{}).pop('PP001260M',None)
 data['categories']=[]
 data.pop('file_month',None);data.pop('snapshot_date',None);data.pop('seed_date',None)
 data['version']='4.0-official'
 return data

def update():
 data=clean_public(json.loads(DATA.read_text(encoding='utf8'))); stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'); status=data.setdefault('status',{}); data['last_attempt']=now(); ok=0
 def install(id,points,meta):
  data['series'][id]={**meta,'points':points,'retrieved':now()};status[id]={'state':'ok','checked':now()}
 def fail(id,e):status[id]={'state':'error','checked':now(),'message':str(e)[:250]}
 with cf.ThreadPoolExecutor(max_workers=6) as ex:
  jobs={ex.submit(fetch_fred,id):id for id in SPECS}
  for f in cf.as_completed(jobs):
   id=jobs[f]
   try:
    points,raw=f.result(); archive(id+'.csv',raw,stamp)
    old=data['series'].get(id,{}).get('points',{});
    if old and max(points)<max(old):raise ValueError('source older than cached data')
    install(id,points,SPECS[id]);ok+=1
   except Exception as e:fail(id,e)
 for name,url,parser in [('SF_DISP',DISP,dispersion_parse),('SF_SUPPLY','https://www.frbsf.org/wp-content/uploads/supply-demand-pce-core-yoy-chart-4.csv',supply_parse)]:
  try:
   raw=get(url);archive(name+('.html' if name=='SF_DISP' else '.csv'),raw,stamp); pts=parser(raw)
   for id,p in pts.items():
    old=data['series'].get(id,{}).get('points',{}); merged={**old,**p};install(id,merged,dict(label=id,kind='pp' if name=='SF_SUPPLY' else 'rate',group=name,agency='San Francisco Fed',url=SUP if name=='SF_SUPPLY' else DISP))
   status[name]={'state':'ok','checked':now()};ok+=1
  except Exception as e:fail(name,e)
 try:
  try:
   reg=get(BEA_FLAT+'SeriesRegister.txt'); raw=get(BEA_FLAT+'nipadataM.txt')
   pts=official_detail_parse(reg,raw)
  except Exception:
   z=zipfile.ZipFile(io.BytesIO(get('https://www.bea.gov/national/Release/TXT/FlatFiles.ZIP')))
   reg=z.read('SeriesRegister.txt'); raw=z.read('nipadataM.txt')
  pts=official_detail_parse(reg,raw)
  # Store only the selected official observations, not the large full flat file on each run.
  prior=[max(v['points']) for k,v in data['series'].items() if k.startswith('bea_') and k.endswith('_contrib') and v.get('points')]
  current=max(pts['bea_software_contrib']['points'])
  if prior and current<max(prior):raise ValueError('BEA detailed release older than cache')
  archive('BEA_selected.json',json.dumps(pts,ensure_ascii=False).encode('utf8'),stamp)
  for k,v in pts.items():install(k,v['points'],{a:b for a,b in v.items() if a!='points'})
  status['BEA_DETAIL']={'state':'ok','checked':now(),'month':current,'series':len(pts)};ok+=1
  try:
   p,derived=panel.parse(reg,raw)
   target=SITE/'pce_panel.json'
   if target.exists() and p['latest']<json.loads(target.read_text(encoding='utf8'))['latest']:raise ValueError('basket older than cache')
   panel.save_panel(p,target)
   for k,v in derived.items():install(k,v['points'],{a:b for a,b in v.items() if a!='points'})
   data['panel']={k:p[k] for k in ('latest','coverage','unmatched')};data['panel']['count']=len(p['items'])
   status['BEA_PANEL']={'state':'ok','checked':now(),'month':p['latest'],'items':len(p['items'])};ok+=1
  except Exception as e:fail('BEA_PANEL',e)
 except Exception as e:fail('BEA_DETAIL',e)
 try:
  raw=get(research.CENSUS_URL); pts=research.census_parse(raw)
  for k,p in pts.items():
   old=data['series'].get(k,{}).get('points',{})
   if old and max(p)<max(old):raise ValueError('Census workbook older than cache')
   install(k,p,dict(label={'census_dc':'إنفاق بناء مراكز البيانات','census_nonres':'البناء الخاص غير السكني','census_other':'البناء غير السكني دون مراكز البيانات'}[k],kind='flow',group='ai',agency='US Census',url=research.CENSUS_URL))
  archive('Census_private_SAAR.xlsx',raw,stamp);status['CENSUS_DC']={'state':'ok','checked':now()};ok+=1
 except Exception as e:fail('CENSUS_DC',e)
 macro_v4.update_v4(data,archive,stamp)
 if ok:data['last_success']=now()
 data['pairs']=PAIRS;data['specs']=SPECS
 save(data);print(f'{ok} sources updated; failures retained in status.');return ok

def save(data):
 data=research.run(clean_public(data))
 macro_v4.attach_vintage(data)
 SITE.mkdir(exist_ok=True); text=json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')); tmp=DATA.with_suffix('.tmp');tmp.write_text(text,encoding='utf8');tmp.replace(DATA)
 template=(ROOT/'template.html').read_text(encoding='utf8'); html=template.replace('/*DATA*/null',text.replace('</','<\\/'));p=SITE/'index.html'; t=p.with_suffix('.tmp');t.write_text(html,encoding='utf8');t.replace(p)

def seed(path):
 from openpyxl import load_workbook
 w=load_workbook(path,read_only=True,data_only=True);rows=list(w['Static'].values); dates=[monthparse(x) for x in rows[0][4:]]
 series={}; cats=[]; skip=False
 for i,r in enumerate(rows[1:],1):
  level,label,_,weight=r[:4];
  if not isinstance(level,int):continue
  points={d:v for d,x in zip(dates,r[4:]) if d and (v:=num(x)) is not None}
  if not points:continue
  id='file_'+str(i); meta=dict(label=label,kind='rate' if level==0 else 'pp',group='file',agency='الملف المرفق',url='',points=points,level=level,weight=num(weight));series[id]=meta
  if level==1:skip=label=='Nonprofits'
  nextlevel=rows[i+1][0] if i+1<len(rows) else -1
  if level>0 and not skip and (not isinstance(nextlevel,int) or nextlevel<=level) and meta['weight'] is not None:cats.append(id)
 # Only public observations explicitly verified on source pages. No synthetic levels.
 for id,p in {'PCETRIM12M159SFRBDAL':{'2026-10':2.4},'MPCEI02FRBCLE':{'2026-09':2.66557},'IZ3344':{'2025-01':76.1,'2025-02':76,'2025-03':76,'2025-04':75.8,'2025-05':75.5,'2025-06':75,'2025-07':74.9,'2025-08':77,'2025-09':77,'2025-11':77.4,'2025-12':77.3,'2026-01':78.1,'2026-02':83.4,'2026-03':85.1,'2026-04':91.1,'2026-05':96.4,'2026-06':98}}.items():series[id]={**SPECS[id],'points':p,'retrieved':None,'note':'لقطة من صفحة المصدر، ليست مزامنة مباشرة'}
 data=dict(series=series,categories=cats,pairs=PAIRS,specs=SPECS,status={},last_attempt=None,last_success=None,seed_date='2026-12-09',file_month='2026-10');save(data)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--seed');p.add_argument('--update',action='store_true');p.add_argument('--render',action='store_true');a=p.parse_args()
 if a.seed:seed(a.seed)
 if a.update:raise SystemExit(0 if update() else 1)
 if a.render:save(json.loads(DATA.read_text(encoding='utf8')))
