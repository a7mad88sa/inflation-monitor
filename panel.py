"""A transparent research panel from official BEA data, using the MIT tidyusmacro
177-component mapping. It is not a reproduction of the Dallas official estimator."""
import csv,io,math,re,datetime as dt,json
from pathlib import Path
from collections import defaultdict
ROOT=Path(__file__).resolve().parent
MAPPING=ROOT/'pce_components.csv'
def rows(raw):
 return csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
def norm(s):return re.sub(r'[^a-z0-9]+',' ',str(s).lower()).strip()
def trim(pairs,lo=.1,hi=.1):
 # Fractional boundary weights; the weights need not sum to one.
 if not pairs or not 0<=lo<1 or not 0<=hi<1 or lo+hi>=1:return None
 total=sum(w for _,w in pairs)
 if total<=0:return None
 left,right=lo*total,(1-hi)*total
 num=den=pos=0.
 for x,w in sorted(pairs):
  keep=max(0,min(pos+w,right)-max(pos,left))
  num+=x*keep;den+=keep;pos+=w
 return num/den if den>0 else None
def prev(m,n):
 y,k=map(int,m.split('-'));i=y*12+k-1-n
 return f'{i//12:04d}-{i%12+1:02d}'
def parse(register,monthly):
 # Validate table membership and unique account codes against the current official register.
 tables=defaultdict(list)
 for r in rows(register):
  code=r.get('%SeriesCode','').strip();label=r.get('SeriesLabel','').strip()
  for t in r.get('TableId:LineNo','').split('|'):
   tab,sep,no=t.strip().partition(':')
   if tab in ('U20403','U20404','U20405') and no.isdigit():
    tables[(tab,int(no))].append((code,label))
 mapping=list(csv.DictReader(MAPPING.open(encoding='utf8')))
 found=[];unmatched=[]
 for r in mapping:
  line=int(r['line_no']); code=r['series_code']; name=r['name']
  p=[x for x in tables['U20404',line] if x[0]==code]
  e=list(dict.fromkeys(tables['U20405',line]));q=list(dict.fromkeys(tables['U20403',line]))
  if len(p)!=1:
   unmatched.append({'line':line,'name':name,'reason':'price mapping changed'});continue
  # Guard against differing table line structure, but allow punctuation/parenthetical references.
  pp=p[0]; e=[x for x in e if norm(x[1])==norm(pp[1])]
  q=[x for x in q if norm(x[1])==norm(pp[1])]
  if len(e)!=1:
   unmatched.append({'line':line,'name':name,'reason':'nominal mapping changed'});continue
  found.append((line,name,pp,e[0],q[0] if len(q)==1 else None))
 # Shared codes cannot silently double count.
 if len({x[2][0] for x in found})!=len(found) or len({x[3][0] for x in found})!=len(found):raise ValueError('duplicate BEA codes in basket')
 wanted={'DPCERC','DPCCRC'}|{z[0] for x in found for z in x[2:] if z}
 store={k:{} for k in wanted}
 for r in rows(monthly):
  code=r.get('%SeriesCode','').strip()
  if code not in store:continue
  m=re.fullmatch(r'(\d{4})[mM](0?[1-9]|1[0-2])',str(r.get('Period','')).strip())
  if not m:continue
  date=f'{int(m[1]):04d}-{int(m[2]):02d}'
  if date>dt.date.today().isoformat()[:7]:continue
  try:v=float(str(r['Value']).replace(',',''))
  except (ValueError,TypeError):continue
  if not math.isfinite(v) or v<=0:continue
  if date in store[code] and store[code][date]!=v:raise ValueError('duplicate BEA observation')
  store[code][date]=v
 items=[]
 for line,name,p,e,q in found:
  if len(store[p[0]])<13 or len(store[e[0]])<13:
   unmatched.append({'line':line,'name':name,'reason':'missing monthly history'});continue
  items.append(dict(line=line,label=p[1],name=name,price_code=p[0],nominal_code=e[0],quantity_code=q[0] if q else None,price=store[p[0]],nominal=store[e[0]],quantity=store[q[0]] if q else {}))
 total=store['DPCERC']; core=store['DPCCRC']
 if len(items)<150 or len(total)<13:raise ValueError(f'insufficient mapping: {len(items)} of {len(mapping)}')
 months=sorted(total); stats=defaultdict(dict)
 for m in months:
  lag=prev(m,1); year=prev(m,12)
  if lag not in total or year not in total:continue
  vals=[]; annual=[]; acc=[]
  for x in items:
   p,e=x['price'],x['nominal']
   if all(t in p and t in e for t in (m,lag)):
    w=(e[m]/total[m]+e[lag]/total[lag])/2
    vals.append((100*math.log(p[m]/p[lag]),w,e[m]/total[m]))
   if all(t in p and t in e for t in (m,year)):
    g=100*(p[m]/p[year]-1);w=e[m]/total[m];annual.append((g,w))
    y2=prev(m,24)
    if y2 in p:acc.append((g>100*(p[year]/p[y2]-1),w))
  cov=sum(wc for _,_,wc in vals);stats['panel_coverage'][m]=100*cov;stats['panel_n'][m]=len(vals)
  # Do not emit aggregate distribution estimates with insufficient expenditure coverage.
  if not .90<=cov<=1.05 or len(vals)<150:continue
  pairs=[(x,w) for x,w,_ in vals];W=sum(w for _,w in pairs);mu=sum(x*w for x,w in pairs)/W
  var=sum(w*(x-mu)**2 for x,w in pairs)/W
  if var>1e-12:stats['panel_skew'][m]=sum(w*(x-mu)**3 for x,w in pairs)/W/var**1.5
  for key,lo,hi in [('panel_trim10',.1,.1),('panel_trim2431',.24,.31)]:
   v=trim(pairs,lo,hi)
   if v is not None:stats[key][m]=100*math.expm1(12*v/100)
  if len(annual)>=150 and .90<=sum(w for _,w in annual)<=1.05:
   stats['panel_above2'][m]=100*sum(x>2 for x,_ in annual)/len(annual)
   stats['panel_above2_weight'][m]=100*sum(w for x,w in annual if x>2)/sum(w for _,w in annual)
   stats['panel_positive'][m]=100*sum(x>0 for x,_ in annual)/len(annual)
  if len(acc)>=150 and .90<=sum(w for _,w in acc)<=1.05:stats['panel_accel'][m]=100*sum(a for a,_ in acc)/len(acc)
 # Composite monthly trims are analytical research measures, not Dallas's exact Fisher weights.
 labels={'panel_coverage':'تغطية الإنفاق الشهري','panel_n':'عدد البنود','panel_skew':'التواء توزيع تغيرات الأسعار الشهرية (مرجح)','panel_trim10':'مقصوص متماثل 10/10: شهر سنوي','panel_trim2431':'مقصوص غير متماثل 24/31: تقريب بحثي شهري سنوي','panel_above2':'نسبة البنود فوق 2% سنوياً','panel_above2_weight':'وزن الإنفاق على البنود فوق 2%','panel_positive':'نسبة البنود ذات تضخم موجب','panel_accel':'نسبة البنود ذات تضخم سنوي متسارع'}
 derived={k:dict(label=labels[k],kind='number' if k in ('panel_n','panel_skew') else 'rate',group='panel',agency='BEA / calculated',url='https://apps.bea.gov/national/Release/TXT/',points=v) for k,v in stats.items()}
 latest=months[-1]; coverage=stats['panel_coverage'].get(latest)
 if coverage is None or not .90<=coverage/100<=1.05 or len(stats['panel_skew'])<12:raise ValueError(f'latest basket coverage invalid: {coverage}')
 out=dict(source='BEA 2.4.3U, 2.4.4U, 2.4.5U',mapping='tidyusmacro MIT; validated against current BEA register',items=items,total=total,core=core,unmatched=unmatched,latest=latest,coverage=coverage)
 return out,derived
def save_panel(p,path):
 text=json.dumps(p,ensure_ascii=False,allow_nan=False,separators=(',',':'))
 if len(text.encode('utf8'))>23*1024*1024:raise ValueError('panel exceeds static asset size guard')
 tmp=path.with_suffix('.tmp');tmp.write_text(text,encoding='utf8');tmp.replace(path)
