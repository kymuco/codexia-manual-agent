"""Loopback-only read-only operator workspace. No grant or effect routes."""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
from datetime import datetime, timezone
from tools import dw92c_registry_v1 as r, dw92c_host_v1 as h
from tools import dw89_program_v1 as j

MAX_WORKS = 100
MAX_TIMELINE = 200
ASSETS = Path(__file__).parent
ASSET_FILES = {'index.html':'dw92c_workspace_index_v1.html','app.js':'dw92c_workspace_app_v1.js','style.css':'dw92c_workspace_style_v1.css'}


def observe(registry, wid, detail=False):
    rec = r.entry(registry, wid)
    view = r.inspect(rec['root'], timeline=detail)
    session, store, _, _, _ = r.load_session(rec['root'])
    frontier = r.project_durable_work_yield(wid, store=store)
    snap = frontier.snapshot
    j.require(snap.revision == view['revision'] and snap.last_event_digest == view['head_digest'], 'WORKSPACE_CONCURRENT_OBSERVATION')
    view.update(objective=snap.work.objective, expires_at=session['config']['expires'], effect_mode=session.get('effect_mode', 'native'), cognition_mode=session['scope']['mode'])
    view['host'] = {'armed': False}
    if wid in h.enrolled(registry):
        try:
            _, path, arm = h.load_arm(registry, wid)
            index, _, after, last, pending = h.history(path, arm)
            view['host'] = dict(armed=True, slices=index-1, last_reason=last['reason'] if last else None, pending_slice_sha256=pending['sha256'] if pending else None, frontier_matches=h.binding(view)==after)
        except Exception:
            view['host'] = dict(armed=None, inspection_blocked=True)
    view['attention'] = None if not frontier.attention else dict(question=frontier.attention.question, reason=frontier.attention.reason)
    view['completion_digest'] = frontier.completion.completion_digest if frontier.completion else None
    j.require(store.snapshot(wid)==snap, 'WORKSPACE_CONCURRENT_OBSERVATION')
    if detail:
        timeline = view['timeline'];view['timeline_total']=len(timeline);view['timeline']=timeline[-MAX_TIMELINE:]
    # Deliberate allowlisted projection: no root, transport, chat IDs, prompt or raw event payload.
    return view


def overview(registry):
    ids = r.ids(registry)
    j.require(len(ids)<=MAX_WORKS,'WORKSPACE_REGISTRY_LIMIT')
    works=[]
    for wid in ids:
        try:works.append(observe(registry,wid))
        except Exception:works.append(dict(work_id=wid,observed_phase='inspection_blocked'))
    return dict(schema='codexia.dw92c.workspace.v1',observed_at=datetime.now(timezone.utc).isoformat(),works=works)


class WorkspaceServer(HTTPServer):
    # One bounded observation at a time; no additional worker threads.
    allow_reuse_address = False
    def __init__(self, registry, port=18763, *, token=None):
        self.registry,_=r.base(registry)
        self.token=token if token is not None else secrets.token_urlsafe(32)
        j.require(type(self.token) is str and len(self.token)>=32 and self.token.isascii(),'WORKSPACE_TOKEN')
        self.assets={name:(ASSETS/file).read_bytes() for name,file in ASSET_FILES.items()}
        super().__init__(('127.0.0.1',port), Handler)
        self.origin=f'http://127.0.0.1:{self.server_port}'
        self.host_header=f'127.0.0.1:{self.server_port}'
    def get_request(self):
        sock,addr=super().get_request();sock.settimeout(10);return sock,addr


class Handler(BaseHTTPRequestHandler):
    server_version='CodexiaWorkspace/1';sys_version=''
    def log_message(self,*args):pass  # Do not write session IDs, URLs or token to access log.
    def reply(self,status,body,content_type):
        self.send_response(status)
        for k,v in {'Content-Type':content_type,'Content-Length':str(len(body)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"}.items():self.send_header(k,v)
        self.end_headers()
        try:self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError):pass
    def data(self,status,value):self.reply(status,json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8'),'application/json; charset=utf-8')
    def do_GET(self):
        if self.headers.get_all('Host')!=[self.server.host_header] or self.headers.get_all('Origin',[]) not in ([],[self.server.origin]):return self.data(403,{'error':'ORIGIN_DENIED'})
        if self.headers.get('Sec-Fetch-Site')=='cross-site':return self.data(403,{'error':'ORIGIN_DENIED'})
        if self.path in ('/','/app.js','/style.css'):
            name='index.html' if self.path=='/' else self.path[1:]
            mime={'index.html':'text/html','app.js':'application/javascript','style.css':'text/css'}[name]
            return self.reply(200,self.server.assets[name],mime+'; charset=utf-8')
        if self.path!='/api/works' and not self.path.startswith('/api/works/'):return self.data(404,{'error':'NOT_FOUND'})
        tokens=self.headers.get_all('X-Codexia-Token',[])
        if len(tokens)!=1 or not tokens[0].isascii() or not hmac.compare_digest(tokens[0],self.server.token):return self.data(403,{'error':'TOKEN_REQUIRED'})
        try:
            if self.path=='/api/works':value=overview(self.server.registry)
            else:
                wid=r.identity(self.path[len('/api/works/'):])
                if wid not in r.ids(self.server.registry):return self.data(404,{'error':'NOT_FOUND'})
                value=observe(self.server.registry,wid,detail=True)
            return self.data(200,value)
        except Exception:
            return self.data(409,{'error':'INSPECTION_BLOCKED','detail':'Observation unavailable. Retry read-only inspection; no effect was authorized.'})
    def denied(self):return self.data(405,{'error':'READ_ONLY'})
    do_POST=do_PUT=do_PATCH=do_DELETE=do_HEAD=do_OPTIONS=do_CONNECT=do_TRACE=denied


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--registry',required=True,type=Path);p.add_argument('--port',type=int,default=18763);x=p.parse_args(argv)
    j.require(1024<=x.port<=65535,'WORKSPACE_PORT')
    with WorkspaceServer(x.registry,x.port) as server:
        print('CODEXIA_WORKSPACE_READ_ONLY',flush=True)
        print('Open this local URL (keep the fragment private):',flush=True)
        print(server.origin+'/#'+server.token,flush=True)
        try:server.serve_forever(poll_interval=.5)
        except KeyboardInterrupt:pass


if __name__=='__main__':main()
