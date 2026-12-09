"""Compare production public assets byte-for-byte against GitHub main."""
import argparse,hashlib,json,time,urllib.request,urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parent
BASE='https://inflation-monitor.abinrasheed.workers.dev'
def sha(raw):return hashlib.sha256(raw).hexdigest()
def check(expected,base=BASE):
 data=json.loads((expected/'data.json').read_bytes());results=[]
 for name in ('index.html','data.json','pce_panel.json'):
  local=(expected/name).read_bytes()
  url=base.rstrip('/')+('/' if name=='index.html' else '/'+name)+'?verify='+sha(local)[:16]
  try:
   req=urllib.request.Request(url,headers={'User-Agent':'InflationMonitorHealth/1.0','Cache-Control':'no-cache','Accept-Encoding':'identity'})
   with urllib.request.urlopen(req,timeout=25) as r:
    status=r.status;final=r.geturl();remote=r.read(30*1024*1024)
   same=sha(local)==sha(remote)
   results.append(dict(asset=name,http=status,match=same,expected=sha(local),actual=sha(remote),size=len(remote),redirected=not final.startswith(base+'/')))
  except Exception as e:results.append(dict(asset=name,match=False,error=str(e)[:180]))
 return dict(version=data.get('version'),last_success=data.get('last_success'),assets=results,ok=all(x['match'] for x in results))
def main():
 p=argparse.ArgumentParser();p.add_argument('--expected',default=str(ROOT/'site'));p.add_argument('--attempts',type=int,default=1);a=p.parse_args()
 for i in range(max(1,min(a.attempts,5))):
  result=check(Path(a.expected));print(json.dumps(result,ensure_ascii=False),flush=True)
  if result['ok']:return
  if i+1<a.attempts:time.sleep(20)
 raise SystemExit('Public production assets differ or cannot be reached')
if __name__=='__main__':main()
