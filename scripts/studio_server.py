"""Taiwan Exam optional local classroom. Binds only to loopback. No cloud calls."""
from __future__ import annotations
import argparse
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sqlite3
from contextlib import closing
from urllib.parse import urlsplit

import commission as design
import editorial_studio as editor
from learning_studio import validate_bank, validate_record
from studio_portal import render

LIMIT = 4 * 1024**2


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _guard_bank(item):
    design.check(item)
    return validate_bank(item)


def local_model(model, port, instruction):
    """Only the explicitly configured loopback text service receives the task."""
    conn = http.client.HTTPConnection("127.0.0.1",port,timeout=150)
    try:
        conn.request("POST","/v1/chat/completions",
                     encode({"model":model,"stream":False,"messages":[{"role":"user","content":instruction}],
                             "response_format":{"type":"json_object"}}),{"Content-Type":"application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError("本機模型未接受請求，請檢查名稱、連接埠與 JSON 格式支援。")
        data = response.read(LIMIT+1)
        if len(data) > LIMIT:
            raise ValueError("請減少題數")
        body = json.loads(data)["choices"][0]["message"]["content"]
        result = json.loads(body)
        if not isinstance(result,dict):
            raise ValueError("模型必須傳回物件")
        return result
    finally:
        conn.close()


def generate(task, ask):
    # The second request receives no model conversation, answer, explanation or raw record.
    bank = ask(design.prompt(task))
    report = design.check(bank,task)
    validate_bank(bank)
    packet = editor.blind(bank)
    response = ask("請只從題面重解並挑戰唯一性，檢查是否缺少條件。只回 JSON 物件。items 為逐題陣列，"
                   "每個物件提供 id、key（從1起算的整數陣列，非選填空陣列）、reasoning（推理）及"
                   " issue（具體歧義或反例，沒有則空字串）。\n"+encode(packet).decode())
    challenge = ask("假設本題答案有可能不唯一。逐題試找反例或另一解法，再給判斷。只讀這份新題面，"
                    "只回 JSON 物件。items 逐題提供 id、key（從1開始的整數陣列，非選填空陣列）、"
                    "reasoning 及 issue（無歧義請留空）。\\n"+encode(packet).decode())
    result = editor.reconcile(bank,[dict(reviewer="同模型/"+role,fingerprint=packet["fingerprint"],
                                         items=raw["items"])
                                  for role,raw in (("盲解",response),("反例",challenge))])
    result["same_model"] = True
    result["notes"] = [response["items"],challenge["items"]]
    return dict(bank=bank,review=result,structure=report,overlap=editor.audit(bank))


class RoomStore:
    """Classes are local assignments. Discard the teacher's editorial notes on publication."""
    def __init__(self, path):
        self.path=path
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""CREATE TABLE IF NOT EXISTS rooms
                 (id TEXT PRIMARY KEY, title TEXT NOT NULL, bank TEXT NOT NULL, active INTEGER DEFAULT 1);
                CREATE TABLE IF NOT EXISTS attempts
                 (room TEXT, id TEXT, data TEXT NOT NULL, PRIMARY KEY (room,id));""")

    def new(self, title, bank):
        title=design._text(title,"班級名稱",60)
        bank=_guard_bank(bank)
        code=secrets.token_urlsafe(18)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO rooms(id,title,bank) VALUES(?,?,?)",(code,title,encode(bank).decode()))
        return {"id":code,"title":title}

    def list(self):
        with closing(sqlite3.connect(self.path)) as db:
            return [dict(id=i,title=t,active=bool(a),attempts=n) for i,t,a,n in db.execute(
                "SELECT r.id,r.title,r.active,(SELECT count(*) FROM attempts WHERE room=r.id) "
                "FROM rooms r ORDER BY r.rowid DESC")]

    def close(self, code):
        with closing(sqlite3.connect(self.path)) as db, db:
            if db.execute("UPDATE rooms SET active=0 WHERE id=?",(code,)).rowcount!=1:
                raise LookupError
        return {"closed":True}

    def load(self, code, teacher=False):
        with closing(sqlite3.connect(self.path)) as db:
            row=db.execute("SELECT title, bank, active FROM rooms WHERE id=?",(code,)).fetchone()
            if not row or not (teacher or row[2]):
                raise LookupError
            if teacher:
                attempts=[json.loads(x[0]) for x in db.execute("SELECT data FROM attempts WHERE room=?",(code,))]
                return {"title":row[0],"attempts":attempts}
            return {"title":row[0],"bank":json.loads(row[1])}

    def submit(self, code, raw):
        clean=validate_record(raw)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT bank FROM rooms WHERE id=? AND active=1",(code,)).fetchone()
            if not row:
                raise LookupError
            items={q["id"]:q for q in json.loads(row[0])["items"]}
            for x in clean["records"]:
                q=items.get(x["id"])
                if not q or any(x[k]!=q[k] for k in ("subject","level","skill")) or (
                    x["kind"]!="blank" and (x["kind"]=="choice")!=bool(q["options"])):
                    raise ValueError("本次作答與派題不符")
            db.execute("INSERT INTO attempts VALUES(?,?,?) ON CONFLICT(room,id) DO UPDATE SET data=excluded.data",
                       (code,clean["attempt"],encode(clean).decode()))
        return {"saved":True,"count":len(clean["records"])}


def make_server(path, port=0, model=None, model_port=1234):
    db=RoomStore(path)
    secret=secrets.token_urlsafe(32)
    class Web(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def send_data(self, code, data, kind="application/json"):
            raw=data if isinstance(data,bytes) else encode(data)
            self.send_response(code)
            for k,v in (("Content-Type",kind+"; charset=utf-8"),("Content-Length",str(len(raw))),
                        ("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),
                        ("Referrer-Policy","no-referrer"),("X-Frame-Options","DENY")):
                self.send_header(k,v)
            self.end_headers()
            self.wfile.write(raw)

        def handle_route(self, post):
            host="127.0.0.1:"+str(self.server.server_port)
            if self.headers.get("Host")!=host or self.headers.get("Origin","http://"+host)!="http://"+host:
                return self.send_data(403,{})
            path=urlsplit(self.path).path
            if not post and path=="/":
                return self.send_data(200,render(live=True).encode(),"text/html")
            if not path.startswith("/api/"):
                return self.send_data(404,{})
            endpoint=path[5:]
            if endpoint not in ("load","submit") and not secrets.compare_digest(
                    self.headers.get("Authorization","").encode(),("Bearer "+secret).encode()):
                return self.send_data(403,{})
            if not post or self.headers.get_content_type()!="application/json":
                return self.send_data(405,{})
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=LIMIT:
                return self.send_data(413,{})
            payload=json.loads(self.rfile.read(n))
            if not isinstance(payload,dict):
                raise ValueError("需要 JSON 物件")
            code=payload.get("id","")
            if not isinstance(code,str):
                raise ValueError("錯誤的代碼")
            if endpoint=="rooms": data={"rooms":db.list(),"model":bool(model)}
            elif endpoint=="create": data=db.new(payload["title"],payload["bank"])
            elif endpoint=="close": data=db.close(code)
            elif endpoint=="load": data=db.load(code)
            elif endpoint=="results": data=db.load(code,True)
            elif endpoint=="submit": data=db.submit(code,payload["record"])
            elif endpoint=="compare":
                for key in ("a","b"):
                    if not isinstance(payload[key],dict) or len(payload[key].get("items",[]))>200:
                        raise ValueError("每份上限 200 個作答單位")
                data=editor.compare(payload["a"],payload["b"])
            elif endpoint=="generate" and model:
                cfg=payload["settings"]
                if not isinstance(cfg,dict) or cfg["mode"]=="模考":
                    raise ValueError("正式模考請使用完整 Skill")
                design._number(cfg.get("n"),1,12,"即時生成題數")
                task=design.brief(**{k:cfg[k] for k in
                     ("subject","topic","n","mode","level","axes","avoid","evidence","lock") if k in cfg})
                if "families" in payload:
                    by_name={r[0]:r for r in design.GUIDE["families"]}
                    chosen=payload["families"]
                    if not isinstance(chosen,list) or len(chosen)>3 or any(
                            name not in by_name or name in task["avoid"] for name in chosen):
                        raise ValueError("請重新選擇素材")
                    task["materials"]=[dict(source_family=k,representation=by_name[k][1:3],
                                             dependency=by_name[k][3]) for k in chosen]
                data=generate(task,lambda msg: local_model(model,model_port,msg))
            else: return self.send_data(404,{})
            self.send_data(200,data)

        def dispatch(self,post):
            try:
                self.handle_route(post)
            except (KeyError,TypeError,IndexError,AttributeError,RecursionError):
                self.send_data(400,{"error":"格式不完整，請檢查題目或作答紀錄。"})
            except LookupError:
                self.send_data(404,{"error":"找不到班級，或已經停止收件。"})
            except ValueError as e:
                self.send_data(400,{"error":str(e)[:160]})
            except (OSError,http.client.HTTPException,sqlite3.Error):
                self.send_data(503,{"error":"本機服務無回應，請檢查模型或資料夾。"})
        def do_GET(self):
            self.dispatch(False)
        def do_POST(self):
            self.dispatch(True)

    server=ThreadingHTTPServer(("127.0.0.1",port),Web)
    server.teacher=f"http://127.0.0.1:{server.server_port}/#teacher={secret}"
    return server


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db",type=Path,required=True)
    ap.add_argument("--port",type=int,default=0)
    ap.add_argument("--model",help="optional local model name for JSON chat completions")
    ap.add_argument("--model-port",type=int,default=1234)
    ap.add_argument("--open",action="store_true")
    args=ap.parse_args()
    with make_server(args.db,args.port,args.model,args.model_port) as srv:
        print("本機教師專用網址，請勿分享",srv.teacher,flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(srv.teacher)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
