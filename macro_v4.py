"""V4: reproducible point-in-time and latest-vintage risk research.
No licensed CDS/ICE data are published. No association is identified as causal."""
import calendar,csv,datetime as dt,io,json,math,re,time,concurrent.futures as cf
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request,urlopen
import numpy as np
from research import shift,grow,value
ROOT=Path(__file__).resolve().parent
CACHE=ROOT/'vintages'
ALFRED='https://alfred.stlouisfed.org/graph/alfredgraph.csv'
EBP='https://www.federalreserve.gov/econresdata/notes/feds-notes/2016/files/ebp_csv.csv'
CENSUS_CURRENT='https://www.census.gov/construction/c30/xlsx/privsa.xlsx'
SITE_URL='https://inflation-monitor.abinrasheed.workers.dev'
SERIES=('PCEPILFE','PCEPI','DPCERA3M086SBEA','CES0500000003')
def get(url,timeout=35):
 with urlopen(Request(url,headers={'User-Agent':'MacroResearchMonitor/4.0'}),timeout=timeout) as r:return r.read()
def number(x):
 try:
  v=float(str(x).replace(',',''))
  return v if math.isfinite(v) else None
 except (ValueError,TypeError):return None
def save_json(path,obj):
 path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.tmp')
 tmp.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,separators=(',',':')),encoding='utf8');tmp.replace(path)
def dates_quarterly(start=2000,today=None):
 today=today or dt.date.today();return [str(d) for y in range(start,today.year+1) for m in (3,6,9,12) if (d:=dt.date(y,m,calendar.monthrange(y,m)[1]))<=today]
def parse_alfred(raw,id,dates):
 reader=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
 fields=reader.fieldnames or [];dc=next((x for x in fields if x.lower() in ('date','observation_date')),None)
 if not dc:raise ValueError('ALFRED date column missing')
 expected={d:id+'_'+d.replace('-','') for d in dates}
 if any(col not in fields for col in expected.values()):raise ValueError('ALFRED vintage headers not exact: '+str(fields[:5]))
 out={d:{} for d in dates}
 for row in reader:
  month=row[dc][:7]
  if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',month):continue
  for d,col in expected.items():
   x=number(row.get(col))
   if x is not None and x>0 and month<=d[:7]:
    if month in out[d]:raise ValueError('duplicate observation')
    out[d][month]=x
 return out
def fetch_vintage_batch(id,dates):
 # Explicit date-tagged headers are mandatory; never accept current FRED values as vintage.
 query={'id':id,'vintage_date':','.join(dates),'cosd':'1989-01-01','coed':dates[-1][:7]+'-01'}
 raw=get(ALFRED+'?'+urlencode(query))
 return parse_alfred(raw,id,dates)
def collect_vintages():
 dates=dates_quarterly();CACHE.mkdir(exist_ok=True)
 store={};errors=[];jobs=[]
 for id in SERIES:
  path=CACHE/(id+'.json')
  old=json.loads(path.read_text()) if path.exists() else {}
  # Keep validated snapshots, retry empty/unavailable ones only on new calendar year.
  store[id]=old
  missing=[d for d in dates if d not in old]
  for i in range(0,len(missing),8):jobs.append((id,missing[i:i+8]))
 def task(item):
  id,ds=item
  try:return id,fetch_vintage_batch(id,ds),[]
  except Exception as e:
   # Fallback to single vintage if batching changes; bounded attempts per batch.
   out={};fails=[]
   for d in ds:
    try:out.update(fetch_vintage_batch(id,[d]))
    except Exception as ex:fails.append((id,d,str(ex)[:120]))
   return id,out,fails
 with cf.ThreadPoolExecutor(max_workers=6) as ex:
  futures=[ex.submit(task,j) for j in jobs]
  for future in cf.as_completed(futures):
   id,pts,fail=future.result();store[id].update(pts);errors.extend(fail)
   save_json(CACHE/(id+'.json'),store[id])
 for id,p in store.items():save_json(CACHE/(id+'.json'),p)
 coverage={k:sum(bool(v) for v in x.values()) for k,x in store.items()}
 return store,dict(requested=len(dates),coverage=coverage,errors=errors[:20],failure_count=len(errors),source=ALFRED)
def growth(p,m,n,annual=True):
 a,b=p.get(m),p.get(shift(m,-n))
 return 100*((a/b)**(12/n if annual else 1)-1) if a and b and a>0 and b>0 else None
def rows_pti(store,h):
 # Decision date = calendar quarter end; use latest common observed month.
 dates=sorted(set.intersection(*(set(store[id]) for id in SERIES)))
 records=[]
 for d in dates:
  p,c,r,w=[store[id][d] for id in SERIES]
  common=set(p)&set(c)&set(r)
  if not common:continue
  anchor=max(common)
  if anchor<shift(d[:7],-3):continue
  b=growth(p,anchor,h);head=growth(c,anchor,6);real=growth(r,anchor,6)
  wage=growth(w,shift(anchor,-1),12,False)
  if not all(x is not None for x in (b,head,real,wage)):continue
  target=shift(anchor,h);outcome=None
  for later in dates:
   if later<=d or later[:7]<target:continue
   pp,cc,rr=[store[id][later] for id in SERIES[:3]]
   a=growth(pp,target,h);pi=growth(cc,target,h);q=growth(rr,target,h)
   if all(v is not None for v in (a,pi,q)):
    outcome=(later,a,pi,q);break
   if later[:7]>shift(target,6):break
  records.append(dict(origin=d,anchor=anchor,target=target,b=b,wage=wage,head=head,real=real,outcome=outcome))
 return records
def rmse(a):return float(np.sqrt(np.mean(np.square(a))))
def forecast_pti(store):
 result=[]
 for h in (3,6):
  rows=rows_pti(store,h);errors=[]
  for r in rows:
   train=[z for z in rows if z['outcome'] and z['outcome'][0]<=r['origin'] and z['origin']<r['origin']]
   if not r['outcome'] or r['origin']<'2010-01-01' or len(train)<24:continue
   y=np.array([z['outcome'][1] for z in train]);a=np.array([[1,z['b']] for z in train]);b=np.array([[1,z['b'],z['wage']] for z in train])
   ar=float(np.array([1,r['b']])@np.linalg.lstsq(a,y,rcond=None)[0])
   f=float(np.array([1,r['b'],r['wage']])@np.linalg.lstsq(b,y,rcond=None)[0])
   actual=r['outcome'][1];errors.append([r['origin'],r['anchor'],r['target'],r['outcome'][0],actual,f,ar,r['b']])
  if errors:
   x=np.array([z[4:] for z in errors],float)
   model,ar,naive=[rmse(x[:,0]-x[:,i]) for i in (1,2,3)]
   result.append(dict(h=h,n=len(errors),rmse=model,ar=ar,naive=naive,skill=100*(1-model/ar) if ar else None,skill_naive=100*(1-model/naive) if naive else None,first=errors[0][0],last=errors[-1][0],records=errors,status='exploratory'))
 return result
def logistic(X,y,x):
 X=np.asarray(X,float);y=np.asarray(y,float);x=np.asarray(x,float)
 mu=X.mean(0);sd=X.std(0);sd[sd<1e-8]=1
 Z=np.column_stack([np.ones(len(X)),(X-mu)/sd]);zz=np.r_[1,(x-mu)/sd]
 beta=np.zeros(Z.shape[1]);pen=np.diag([0]+[1.]*(Z.shape[1]-1))
 for _ in range(40):
  p=1/(1+np.exp(-np.clip(Z@beta,-30,30)))
  H=Z.T@((p*(1-p))[:,None]*Z)+pen+np.eye(len(beta))*1e-7
  delta=np.linalg.solve(H,Z.T@(y-p)-pen@beta);beta+=delta
  if np.max(abs(delta))<1e-7:break
 return float(1/(1+np.exp(-np.clip(zz@beta,-30,30))))
def stag_pti(store):
 rows=rows_pti(store,6);results=[]
 for pi,q in ((3,1),(2.5,0),(4,1)):
  event=lambda z:int(z['outcome'][2]>pi and z['outcome'][3]<q)
  feat=lambda z:[z['head'],z['real'],z['wage']]
  obs=[]
  for r in rows:
   train=[z for z in rows if z['outcome'] and z['outcome'][0]<=r['origin'] and z['origin']<r['origin']]
   y=[event(z) for z in train]
   if not r['outcome'] or r['origin']<'2010-01-01' or len(y)<32 or min(sum(y),len(y)-sum(y))<3:continue
   obs.append([r['origin'],event(r),logistic([feat(z) for z in train],y,feat(r)),(sum(y)+1)/(len(y)+2)])
  if not obs:continue
  a=np.array([z[1:] for z in obs]);brier=float(np.mean((a[:,0]-a[:,1])**2));baseline=float(np.mean((a[:,0]-a[:,2])**2))
  n_events=int(a[:,0].sum());skill=100*(1-brier/baseline) if baseline else None
  # Require sufficient out-of-sample events and performance vs historical frequency.
  # Even passing this screening is not proof of calibration; no live probability published.
  bins=[]
  for lo in (0,.2,.4,.6,.8):
   mask=(a[:,1]>=lo)&(a[:,1]<(lo+.2) if lo<.8 else a[:,1]<=1)
   if mask.sum():bins.append(dict(n=int(mask.sum()),pred=float(a[mask,1].mean()),actual=float(a[mask,0].mean())))
  results.append(dict(pi=pi,q=q,h=6,n=len(a),events=n_events,brier=brier,baseline=baseline,skill=skill,bins=bins,status='candidate' if n_events>=10 and skill and skill>0 else 'not_approved',first=obs[0][0],last=obs[-1][0],records=obs))
 return results
def local_projection(data):
 s=data['series'];months=sorted(s.get('census_dc',{}).get('points',{}));out=[]
 def lg(k,t,n):
  a,b=value(s,k,t),value(s,k,shift(t,-n))
  return 100*math.log(a/b) if a and b and a>0 and b>0 else None
 def sub(a,b):return a-b if a is not None and b is not None else None
 def shock(t):return sub(lg('census_dc',t,3),lg('census_other',t,3))
 # Lagged controls only, no instrument: relative investment growth is endogenous.
 for target,base in [('CUSR0000SEHF01','PCEPI'),('IZ3344','IREXFUELS'),('bea_software_price','PCEPILFE'),('bea_computers_price','PCEPILFE')]:
  for h in (-6,0,3,6,12):
   R=[]
   for t in months:
    x=shock(t);lag=shift(t,-1);y=sub(lg(target,shift(t,h),abs(h) if h else 1),lg(base,shift(t,h),abs(h) if h else 1)) if h<0 else sub(lg(target,shift(t,h),h or 1),lg(base,shift(t,h),h or 1))
    # For placebo h=-6, outcome change precedes shock (t-12 to t-6).
    c=[shock(shift(t,-3)),sub(lg(target,lag,3),lg(base,lag,3)),lg('DPCERA3M086SBEA',lag,3),lg('MCOILWTICO',lag,3),lg('TWEXBGSMTH',lag,3)]
    if x is not None and y is not None and all(v is not None for v in c):R.append((t,y,x/10,*c))
   if len(R)<60:continue
   arr=np.array([r[1:] for r in R]);Y=arr[:,0];X=np.column_stack([np.ones(len(arr)),arr[:,1:]])
   if np.linalg.matrix_rank(X)<X.shape[1]:continue
   inv=np.linalg.pinv(X.T@X);b=inv@X.T@Y;e=Y-X@b;xe=X*e[:,None];S=xe.T@xe
   L=min(max(6,abs(h)+3),len(e)-1)
   for l in range(1,L+1):
    G=xe[l:].T@xe[:-l];S+=(1-l/(L+1))*(G+G.T)
   V=inv@S@inv*len(e)/(len(e)-X.shape[1]);se=math.sqrt(max(float(V[1,1]),0))
   out.append(dict(target=target,h=h,n=len(R),beta=float(b[1]),se=se,lo=float(b[1]-1.96*se),hi=float(b[1]+1.96*se),first=R[0][0],last=R[-1][0],status='association_only'))
 return out
def ebp_parse(raw):
 # Fed's published monthly data. Identify named fields, do not guess their meaning.
 import pandas as pd
 for skip in range(12):
  try:
   d=pd.read_csv(io.BytesIO(raw),skiprows=skip)
   norm=lambda s:re.sub(r'[^a-z0-9]','',str(s).lower())
   names={norm(c):c for c in d.columns}
   date=next((v for k,v in names.items() if k in ('date','month','observationdate','time')),None)
   cols={k:next((v for n,v in names.items() if n in aliases),None) for k,aliases in {'fed_ebp':('ebp','excessbondpremium'),'fed_gz':('gzspread','gz','gilchristzakrajsekspread'),'fed_recession':('recessionprob','recessionprobability','probrec','probabilityofrecession','recessionrisk')}.items()}
   if not date or not cols['fed_ebp']:continue
   out={k:{} for k,v in cols.items() if v}
   for _,r in d.iterrows():
    stamp=pd.to_datetime(str(r[date]),errors='coerce')
    if pd.isna(stamp):continue
    m=stamp.strftime('%Y-%m')
    if m>dt.date.today().isoformat()[:7]:continue
    for k,p in out.items():
     v=number(r[cols[k]])
     if v is not None:p[m]=v
   if len(out['fed_ebp'])>=24:return {k:p for k,p in out.items() if p}
  except Exception:continue
 raise ValueError('Fed EBP headers require review')
def census_current_parse(raw):
 # Current private SAAR table: categories are rows, recent months columns.
 from openpyxl import load_workbook
 w=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
 def norm(v):return re.sub(r'[^a-z0-9]+',' ',str(v or '').lower()).strip()
 def date(v):
  if isinstance(v,(dt.datetime,dt.date)):return v.strftime('%Y-%m')
  for f in ('%b %Y','%B %Y','%b-%y','%b-%Y','%Y-%m','%m/%Y','%m/%d/%Y','%Y-%m-%d'):
   try:return dt.datetime.strptime(str(v).strip().replace('*',''),f).strftime('%Y-%m')
   except ValueError:pass
  return None
 for sheet in w:
  rows=list(sheet.values);dc=nr=None
  for row in rows:
   labels=[norm(v) for v in row[:4]]
   if any(x in ('data center','data centers','data centre','data centres') for x in labels):dc=row
   if any(x in ('nonresidential','total nonresidential','non residential') for x in labels):nr=row
  if dc is None or nr is None:continue
  best={}
  for i,row in enumerate(rows[:20]):
   out={}
   for j,v in enumerate(row):
    m=date(v)
    if not m:
     # Year may be on the adjacent header row, with repeated or merged headings.
     month=norm(v).split(' ')[0][:3]
     if month in ('jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec'):
      years=[]
      for up in rows[max(0,i-3):i+2]:
       for k in range(j,-1,-1):
        yy=re.search(r'\b(20\d{2})\b',str(up[k] if k<len(up) else ''))
        if yy:years.append(int(yy[1]));break
      if years:
       try:m=dt.datetime.strptime(month+' '+str(years[-1]),'%b %Y').strftime('%Y-%m')
       except ValueError:pass
    if not m or m>dt.date.today().isoformat()[:7] or j>=min(len(dc),len(nr)):continue
    a,b=number(dc[j]),number(nr[j])
    if a is not None and b is not None and 0<a<=b:out[m]=(a,b)
   if len(out)>len(best):best=out
  if len(best)>=2:return {'census_dc':{m:v[0] for m,v in best.items()},'census_nonres':{m:v[1] for m,v in best.items()},'census_other':{m:v[1]-v[0] for m,v in best.items()}}
 raise ValueError('Census current table schema requires review')
def update_v4(data,archive,stamp):
 s=data['series'];status=data['status']
 def install(k,p,label,agency,url,kind='rate'):
  old=s.get(k,{}).get('points',{})
  if old and max(p)<max(old):raise ValueError('source older than cache')
  s[k]=dict(label=label,kind=kind,group='v4',agency=agency,url=url,points=p)
  status[k]={'state':'ok','checked':dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
 def err(k,e):status[k]={'state':'error','message':str(e)[:200]}
 try:
  try:raw=get(EBP)
  except Exception:raw=get('https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv')
  pts=ebp_parse(raw);archive('fed_ebp.csv',raw,stamp)
  for k,p in pts.items():install(k,p,{'fed_ebp':'Excess Bond Premium','fed_gz':'Gilchrist–Zakrajšek spread','fed_recession':'Fed model recession risk (original units)'}[k],'Federal Reserve',EBP)
  status['FED_EBP']={'state':'ok','month':max(pts['fed_ebp'])}
 except Exception as e:err('FED_EBP',e)
 try:
  raw=get(CENSUS_CURRENT);pts=census_current_parse(raw)
  for k,p in pts.items():
   old=s.get(k,{}).get('points',{});overlap=set(old)&set(p)
   if old and not overlap and min(p)>shift(max(old),1):raise ValueError('Census current/history gap')
   # Require reasonable overlapping value agreement to detect annual-rate/unit errors.
   if overlap and any(not .7<=p[m]/old[m]<=1.3 for m in overlap if old[m]>0):raise ValueError('Census current/history unit or revision discrepancy')
  for k,p in pts.items():
   old=s.get(k,{});merged={**old.get('points',{}),**p};install(k,merged,old.get('label',k),'US Census',CENSUS_CURRENT,'flow')
  archive('Census_current_private.xlsx',raw,stamp);status['CENSUS_CURRENT']={'state':'ok','month':max(pts['census_dc'])}
 except Exception as e:err('CENSUS_CURRENT',e)
 for k,ids in [('credit_hqm_gap',['HQMCB10YRP','GS10']),('credit_hqm_curve',['HQMCB30YRP','HQMCB10YRP'])]:
  a,b=ids;p={m:v-value(s,b,m) for m,v in s.get(a,{}).get('points',{}).items() if value(s,b,m) is not None}
  if p:install(k,p,{'credit_hqm_gap':'HQM 10Y minus Treasury 10Y (not OAS)','credit_hqm_curve':'HQM 30Y minus 10Y'}[k],'US Treasury / calculated','https://home.treasury.gov/data/treasury-coupon-issues-and-corporate-bond-yield-curve/corporate-bond-yield-curve','pp')
 data['v4']=data.get('v4',{})
 data['v4']['ai_lp']=local_projection(data)
 data['v4']['latest_risk']=latest_risk(data)
 data['v4']['cds_status']='restricted; not redistributed; source DTCC internal/personal use'
 # The expensive vintage backfill runs in a separate workflow, not on every daily refresh.
 path=ROOT/'vintage_results.json'
 if path.exists():
  obj=json.loads(path.read_text(encoding='utf8'));data['v4']['vintage']=obj
 return data
def attach_vintage(data):
 data.setdefault('v4',{})
 cc=data.get('status',{}).get('CENSUS_CURRENT',{})
 if cc.get('month') and cc['month']<shift(dt.date.today().isoformat()[:7],-3):
  cc['state']='stale';cc['message']='Retrieved successfully but detailed observation lags current calendar by more than three months; no extrapolation.'
 path=ROOT/'vintage_results.json'
 if path.exists():
  obj=json.loads(path.read_text(encoding='utf8'));data['v4']['vintage']=obj
  meta=obj['meta'];counts=meta['coverage']
  data['status']['ALFRED']={'state':'ok' if min(counts.values(),default=0)>=40 else 'error','coverage':counts,'requested':meta['requested'],'failure_count':meta['failure_count'],'date':obj['date']}
 else:data['status']['ALFRED']={'state':'pending','message':'Separate vintage workflow has not completed'}
 return data

def latest_risk(data):
 # Separate diagnostic backtest on latest revised data; not real time.
 s=data['series'];months=sorted(s.get('PCEPI',{}).get('points',{}));rows=[]
 for m in months:
  a=grow(s,'PCEPI',m,6,True);b=grow(s,'DPCERA3M086SBEA',m,6,True)
  c=grow(s,'CES0500000003',shift(m,-1),12)
  future=shift(m,6);pi=grow(s,'PCEPI',future,6,True);q=grow(s,'DPCERA3M086SBEA',future,6,True)
  if all(v is not None for v in (a,b,c)):rows.append((m,[a,b,c],pi,q))
 out=[]
 for cutoff,weak in ((3,1),(2.5,0),(4,1)):
  obs=[]
  for m,x,pi,q in rows:
   train=[z for z in rows if z[0]<=shift(m,-7) and z[2] is not None and z[3] is not None]
   y=[int(z[2]>cutoff and z[3]<weak) for z in train]
   if len(y)<60 or min(sum(y),len(y)-sum(y))<5 or pi is None or q is None:continue
   obs.append([m,int(pi>cutoff and q<weak),logistic([z[1] for z in train],y,x),(sum(y)+1)/(len(y)+2)])
  if not obs:continue
  a=np.array([z[1:] for z in obs]);base=float(np.mean((a[:,0]-a[:,2])**2));br=float(np.mean((a[:,0]-a[:,1])**2))
  out.append(dict(pi=cutoff,q=weak,n=len(a),events=int(sum(a[:,0])),brier=br,baseline=base,skill=100*(1-br/base) if base else None,first=obs[0][0],last=obs[-1][0],status='latest_vintage_exploratory'))
 return out

def vintage_main():
 store,meta=collect_vintages()
 result=dict(meta=meta,forecasts=forecast_pti(store),stagflation=stag_pti(store),date=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'),method='Quarter-end ALFRED snapshots; target first subsequent available quarterly snapshot, not exact first release.')
 save_json(ROOT/'vintage_results.json',result)
 print(json.dumps(dict(meta=meta,forecasts=[{k:v for k,v in x.items() if k!='records'} for x in result['forecasts']],stagflation=[{k:v for k,v in x.items() if k!='records'} for x in result['stagflation']]),ensure_ascii=False))
 if min(meta['coverage'].values(),default=0)<40:raise SystemExit('Insufficient validated ALFRED snapshots')
if __name__=='__main__':vintage_main()
