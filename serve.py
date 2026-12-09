"""Local HTTP site, manual refresh and daily scheduled refresh (while running)."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import argparse, json, threading, time
from functools import partial
from monitor import SITE, update
lock=threading.Lock()
def refresh():
 with lock:
  return update()
def loop(hours):
 while True:
  time.sleep(hours*3600)
  try:refresh()
  except Exception as e: print('Update error:',str(e),flush=True)
class Handler(SimpleHTTPRequestHandler):
 def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(SITE),**kwargs)
 def do_POST(self):
  if self.path!='/api/refresh':self.send_error(404);return
  # local-only server; reject cross-origin form/fetch requests
  origin=self.headers.get('Origin');host=self.headers.get('Host')
  if origin and origin not in ('http://'+str(host),'https://'+str(host)):
   self.send_error(403);return
  try:
   n=refresh();payload={'ok':n>0,'successful_sources':n,'message':'راجع سجل المصادر إذا فشل الجلب'}
  except Exception as e:payload={'ok':False,'message':str(e)}
  b=json.dumps(payload,ensure_ascii=False).encode();self.send_response(200);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8000);p.add_argument('--hours',type=float,default=24);p.add_argument('--update-on-start',action='store_true');a=p.parse_args()
 if a.hours<=0:raise ValueError('hours must be positive')
 threading.Thread(target=loop,args=(a.hours,),daemon=True).start()
 if a.update_on_start:threading.Thread(target=refresh,daemon=True).start()
 print(f'http://127.0.0.1:{a.port}',flush=True);ThreadingHTTPServer(('127.0.0.1',a.port),Handler).serve_forever()
