"""Research metrics, not causal or real-time forecast claims. Latest-vintage backtests."""
import math, datetime as dt, csv, io, re
import numpy as np
from collections import defaultdict

def shift(m,n):
 y,k=map(int,m.split('-')); i=y*12+k-1+n
 return f'{i//12:04d}-{i%12+1:02d}'
def value(s,k,m):return s.get(k,{}).get('points',{}).get(m)
def grow(s,k,m,n=12,annual=False):
 a,b=value(s,k,m),value(s,k,shift(m,-n))
 return 100*((a/b)**(12/n if annual else 1)-1) if a is not None and b is not None and a>0 and b>0 else None
def calc(s,keys,m,fn):
 vals=[value(s,k,m) for k in keys]
 return fn(*vals) if all(v is not None for v in vals) else None
def diff(a,b):return a-b if a is not None and b is not None else None
def ratio(a,b):return a/b if b>0 else None

def completed_month_parse(raw,id):
 rd=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
 date=next((c for c in rd.fieldnames or [] if c.lower() in ('date','observation_date')),None)
 if not date or id not in rd.fieldnames:raise ValueError('FRED schema mismatch')
 buckets=defaultdict(list); today=dt.date.today().isoformat()[:7]; seen=set()
 for r in rd:
  day=r[date]
  if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day) or day[:7]>=today:continue
  try:v=float(r[id])
  except (ValueError,TypeError):continue
  if not math.isfinite(v):continue
  if day in seen:raise ValueError('duplicate observation')
  seen.add(day);buckets[day[:7]].append(v)
 out={m:sum(v)/len(v) for m,v in buckets.items() if len(v)>=3}
 if len(out)<13:raise ValueError('insufficient monthly history')
 return out

def quarter_reserves(s,m):
 g=value(s,'GDP',m);vals=[value(s,'WRESBAL',shift(m,i)) for i in (0,1,2)]
 return sum(vals)/3/g/10 if g and all(v is not None for v in vals) else None
def trailing_deficit(s,m):
 v=[value(s,'MTSDS133FMS',shift(m,-i)) for i in range(12)]
 return -sum(v)/1000 if all(x is not None for x in v) else None
def research_series(data):
 s=data['series']; months=sorted({m for k in ('PCEPILFE','UNRATE','JTSJOL','FEDFUNDS','ULCNFB','GS10','NFCI','WRESBAL') for m in s.get(k,{}).get('points',{})})
 definitions={
 'm_momentum':('زخم الأساسي: 3 أشهر ناقص 6 أشهر','pp',lambda m:diff(grow(s,'PCEPILFE',m,3,True),grow(s,'PCEPILFE',m,6,True))),
 'm_gap':('فجوة الأساسي والمقصوص','pp',lambda m:diff(grow(s,'PCEPILFE',m),value(s,'PCETRIM12M159SFRBDAL',m))),
 'm_market_gap':('فجوة الأساسي الكلي والسوقي','pp',lambda m:diff(grow(s,'PCEPILFE',m),grow(s,'DPCXRG3M086SBEA',m))),
 'm_vu':('الشواغر لكل عاطل','ratio',lambda m:calc(s,['JTSJOL','UNEMPLOY'],m,ratio)),
 'm_wage':('نمو الأجور السنوي','rate',lambda m:grow(s,'CES0500000003',m)),
 'm_jobs':('متوسط خلق الوظائف لثلاثة أشهر (ألف)','number',lambda m:None if value(s,'PAYEMS',m) is None or value(s,'PAYEMS',shift(m,-3)) is None else (value(s,'PAYEMS',m)-value(s,'PAYEMS',shift(m,-3)))/3),
 'm_income_gap':('نمو الاستهلاك الحقيقي ناقص الدخل الحقيقي','pp',lambda m:diff(grow(s,'DPCERA3M086SBEA',m),grow(s,'DSPIC96',m))),
 'm_curve':('انحدار 10 سنوات – 3 أشهر','pp',lambda m:calc(s,['GS10','TB3MS'],m,lambda a,b:a-b)),
 'm_curve2':('انحدار 10 سنوات – سنتين','pp',lambda m:calc(s,['GS10','GS2'],m,lambda a,b:a-b)),
 'm_real_policy':('الفائدة الفعلية ناقص التضخم الأساسي السنوي (لاحقة)','pp',lambda m:diff(value(s,'FEDFUNDS',m),grow(s,'PCEPILFE',m))),
 'm_import_gap':('تضخم واردات السلع الرأسمالية ناقص الاستهلاكية','pp',lambda m:diff(grow(s,'IR2',m),grow(s,'IR4',m))),
 'm_chip_gap':('تضخم واردات الشرائح ناقص أسعار منتجي الشرائح','pp',lambda m:diff(grow(s,'IZ3344',m),grow(s,'PCU33443344',m))),
 'm_ulc':('تكلفة وحدة العمل: نمو سنوي (فصلي)','rate',lambda m:grow(s,'ULCNFB',m)),
 'm_prod':('إنتاجية العمل: نمو سنوي (فصلي)','rate',lambda m:grow(s,'OPHNFB',m)),
 'm_customs_ratio':('إيرادات الجمارك / واردات السلع: مؤشر تقريبي (فصلي)','rate',lambda m:calc(s,['B235RC1Q027SBEA','A255RC1Q027SBEA'],m,lambda a,b:100*a/b if b>0 else None)),
 'm_interest_gdp':('مدفوعات فوائد الحكومة / GDP (فصلي)','rate',lambda m:calc(s,['A091RC1Q027SBEA','GDP'],m,lambda a,b:100*a/b if b>0 else None)),
 'm_debt_gdp':('الدين الفيدرالي الإجمالي / GDP (فصلي)','rate',lambda m:calc(s,['GFDEBTN','GDP'],m,lambda a,b:a/b/10 if b>0 else None)),
 'm_reserve_gdp':('متوسط احتياطيات المصارف الفصلية / GDP','rate',lambda m:quarter_reserves(s,m)),
 'm_deficit_12':('العجز التراكمي لـ12 شهراً (مليار دولار، موجب = عجز)','number',lambda m:trailing_deficit(s,m)),
 'm_price_qty':('تضخم السلع ناقص نمو كمياتها السنوي','pp',lambda m:diff(grow(s,'DGDSRG3M086SBEA',m),grow(s,'DGDSRA3M086SBEA',m))),
 }
 for key,(label,kind,fn) in definitions.items():
  pts={}
  for m in months:
   v=fn(m)
   if v is not None and math.isfinite(v):pts[m]=v
  s[key]=dict(label=label,kind=kind,group='derived',agency='Calculated from public series',url='',points=pts)

def _fit(rows,b,x):
 a=np.asarray(rows,float)
 y=a[:,2]; X=a[:,:2]; ar=np.column_stack([np.ones(len(a)),X[:,0]])
 full=np.column_stack([ar,X[:,1]])
 return float(np.array([1,b])@np.linalg.lstsq(ar,y,rcond=None)[0]),float(np.array([1,b,x])@np.linalg.lstsq(full,y,rcond=None)[0])
def _rmse(x):return float(np.sqrt(np.mean(np.square(x))))
def backtests(data):
 s=data['series']; dates=sorted(s.get('PCEPILFE',{}).get('points',{}))
 features={
 'trim':('المقصوص',lambda m:value(s,'PCETRIM12M159SFRBDAL',m)),
 'median':('الوسيط',lambda m:value(s,'MPCEI02FRBCLE',m)),
 'gap':('فجوة الأساسي والمقصوص',lambda m:diff(grow(s,'PCEPILFE',m),value(s,'PCETRIM12M159SFRBDAL',m))),
 'imports':('الواردات دون الوقود',lambda m:grow(s,'IREXFUELS',m)),
 'chips':('واردات الشرائح',lambda m:grow(s,'IZ3344',m)),
 'producer':('أسعار المنتجين',lambda m:grow(s,'PPIFID',m)),
 'consumption':('الاستهلاك الحقيقي',lambda m:grow(s,'DPCERA3M086SBEA',m)),
 'goods':('تضخم السلع',lambda m:grow(s,'DGDSRG3M086SBEA',m)),
 'services':('تضخم الخدمات',lambda m:grow(s,'DSERRG3M086SBEA',m)),
 'wages':('الأجور',lambda m:value(s,'m_wage',m)),
 'vu':('الشواغر لكل عاطل',lambda m:value(s,'m_vu',m)),
 'market':('الأساسي السوقي',lambda m:grow(s,'DPCXRG3M086SBEA',m)),
 'expectations':('تعادل التضخم 5y5y',lambda m:value(s,'T5YIFRM',m)),
 'nfci':('الظروف المالية',lambda m:value(s,'NFCI',m)),
 'real_policy':('الفائدة الحقيقية اللاحقة',lambda m:value(s,'m_real_policy',m)),
 }
 results=[]
 for h in (3,6):
  for key,(label,fn) in features.items():
   rows=[]
   for t in dates:
    b=grow(s,'PCEPILFE',t,h,True); x=fn(shift(t,-1)); y=grow(s,'PCEPILFE',shift(t,h),h,True)
    if all(v is not None and math.isfinite(v) for v in (b,x,y)):rows.append((t,b,x,y))
   errors=[]
   for t,b,x,y in rows:
    if t<'2010-01':continue
    train=[r[1:] for r in rows if r[0]<=shift(t,-h)]
    if len(train)<60:continue
    ar,p=_fit(train,b,x)
    errors.append((t,y-p,y-ar,y-b,y,p,b))
   if not errors:continue
   e=np.array([r[1:] for r in errors]); post=np.array([r[1:] for r in errors if r[0]>='2020-01'])
   rm,ar,naive=map(_rmse,(e[:,0],e[:,1],e[:,2]))
   gain=100*(1-rm/ar) if ar else None
   pg=100*(1-_rmse(post[:,0])/_rmse(post[:,1])) if len(post) and _rmse(post[:,1]) else None
   results.append(dict(key=key,label=label,h=h,n=len(errors),first=errors[0][0],last=errors[-1][0],rmse=rm,ar=ar,naive=naive,gain=gain,postGain=pg,mae=float(np.mean(abs(e[:,0]))),direction=float(100*np.mean(np.sign(e[:,3]-e[:,5])==np.sign(e[:,4]-e[:,5]))),status='exploratory'))
 return results
def run(data):
 research_series(data)
 data['research']={'backtests':backtests(data),'vintage':'latest-revised; pseudo out-of-sample, not real-time','min_train':60,'feature_lag_months':1}
 return data

CENSUS_URL='https://www.census.gov/construction/c30/xlsx/privsatime.xlsx'
def census_parse(raw):
 from openpyxl import load_workbook
 w=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
 def norm(v):return re.sub(r'[^a-z0-9]+',' ',str(v or '').lower()).strip()
 def date(v):
  if isinstance(v,(dt.datetime,dt.date)):return v.strftime('%Y-%m')
  for f in ('%b %Y','%B %Y','%b-%y','%b-%Y','%Y-%m','%m/%Y','%m/%d/%Y','%Y-%m-%d'):
   try:return dt.datetime.strptime(str(v).strip(),f).strftime('%Y-%m')
   except ValueError:pass
  return None
 for sheet in w:
  rows=list(sheet.values)
  for i,row in enumerate(rows[:25]):
   cols={norm(v):j for j,v in enumerate(row) if v is not None}
   dc=next((j for k,j in cols.items() if k in ('data center','data centers','data centre','data centres')),None)
   nr=next((j for k,j in cols.items() if k in ('nonresidential','total nonresidential','non residential')),None)
   if dc is None or nr is None:continue
   out={'census_dc':{},'census_nonres':{},'census_other':{}}
   year=None
   for row in rows[i+1:]:
    m=next((date(v) for v in row[:min(dc,nr,4)] if date(v)),None)
    if m is None:
     for v in row[:min(dc,nr,4)]:
      if re.fullmatch(r'20\d{2}',str(v).strip()):year=int(v)
     if year:
      for v in row[:min(dc,nr,4)]:
       try:m=dt.datetime.strptime(str(v).strip()[:3]+' '+str(year),'%b %Y').strftime('%Y-%m');break
       except ValueError:pass
    if not m or m>dt.date.today().isoformat()[:7]:continue
    try:a,b=float(row[dc]),float(row[nr])
    except (TypeError,ValueError,IndexError):continue
    if not 0<a<=b:continue
    if m in out['census_dc']:raise ValueError('duplicate Census month')
    out['census_dc'][m]=a;out['census_nonres'][m]=b;out['census_other'][m]=b-a
   if len(out['census_dc'])>=13:return out
 raise ValueError('Census SAAR workbook header/date layout requires review')
