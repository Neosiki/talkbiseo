# -*- coding: utf-8 -*-
"""3단계 시험(복사한 저장소 + 가짜 Supabase 서버). 실제 키·실제 Supabase·실제 카톡 입력 없음.
사용: TALKBISEO_DATA=<복사본 폴더> python tests/sync_test.py   (방 이름·대화 내용은 출력하지 않음)"""
import inspect
import re
import json
import os
import sys
import threading
import uuid

assert os.environ.get("TALKBISEO_DATA"), "복사본 폴더(TALKBISEO_DATA)에서만 돌립니다"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from flask import Flask, request as rq  # noqa: E402
from werkzeug.serving import make_server  # noqa: E402

from talkbiseo import config, kakao, store, sync, web  # noqa: E402

results = []


def check(label, ok, extra=""):
    results.append(bool(ok))
    print(("통과 " if ok else "실패 ") + label, extra)


# ---- 자격 증명은 메모리로(실제 자격 증명 관리자를 건드리지 않음) ----
FAKE_CRED = {}
sync._cred_get = lambda n: FAKE_CRED.get(n, "")
sync._cred_set = lambda n, v: FAKE_CRED.__setitem__(n, v)
sync._cred_del = lambda n: FAKE_CRED.pop(n, None)

# ---- 가짜 Supabase(PostgREST 흉내 + setup.sql의 권한 규칙) ----
PUB, SEC = "sb_publishable_TEST", "sb_secret_TEST"
DB = {"tb_items": {}, "tb_queue": {}}
BODIES = []
TABLES_EXIST = {"v": True}
fake = Flask("fake")


def _role():
    k = rq.headers.get("apikey")
    if rq.headers.get("Authorization"):
        return "bad"  # 새 키는 Authorization에 넣으면 안 됨
    return {PUB: "anon", SEC: "service"}.get(k, "bad")


def _deny():
    return json.dumps({"code": "42501", "message": "permission denied"}), 401


def _filter(rows):
    out = list(rows)
    for k, v in rq.args.items():
        if k in ("select", "limit", "order", "on_conflict"):
            continue
        if v.startswith("eq."):
            out = [r for r in out if str(r.get(k)) == v[3:]]
        elif v.startswith("in.("):
            ids = v[4:-1].split(",")
            out = [r for r in out if str(r.get(k)) in ids]
    return out


@fake.route("/rest/v1/<table>", methods=["GET", "POST", "PATCH", "DELETE"])
def tbl(table):
    BODIES.append(rq.get_data(as_text=True) + " " + rq.full_path)
    if not TABLES_EXIST["v"] or table not in DB:
        return json.dumps({"code": "PGRST205", "message": "not found"}), 404
    role = _role()
    if role == "bad":
        return json.dumps({"message": "Invalid API key"}), 401
    t = DB[table]
    if rq.method == "GET":
        if role == "anon" and table != "tb_items":
            return _deny()
        rows = _filter(t.values())
        if "limit" in rq.args:
            rows = rows[:int(rq.args["limit"])]
        return json.dumps(rows)
    if rq.method == "POST":
        body = rq.get_json()
        body = body if isinstance(body, list) else [body]
        if role == "anon":
            if table != "tb_queue":
                return _deny()
            for b in body:
                if set(b) - {"cipher", "nonce", "status"} or b.get("status", "pending") != "pending":
                    return _deny()
        for b in body:
            if table == "tb_queue":
                b = dict(b, id=b.get("id") or str(uuid.uuid4()), status=b.get("status", "pending"), created_at=f"t{len(t):04d}")
            t[b["id"]] = dict(t.get(b["id"], {}), **b)
        return "", 201
    if role == "anon":
        return _deny()
    rows = _filter(t.values())
    for r in rows:
        if rq.method == "PATCH":
            r.update(rq.get_json())
        else:
            del t[r["id"]]
    return "", 204


srv = make_server("127.0.0.1", 0, fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()
config.save({"supabase_url": f"http://127.0.0.1:{srv.server_port}", "sync_enabled": False})

store.init()
c = store.connect()
c.execute("delete from outbox")
c.commit()
q = lambda s, *a: c.execute(s, a).fetchone()[0]  # noqa: E731

# 1) 연결 시험
check("키 없으면 연결 시험 안내", not sync.test_connection()[0])
sync.set_api_key("publishable", PUB)
sync.set_api_key("secret", SEC)
TABLES_EXIST["v"] = False
ok, msg = sync.test_connection()
check("표가 없으면 setup.sql 안내", not ok and "setup.sql" in msg, msg)
TABLES_EXIST["v"] = True
check("연결 시험 성공", sync.test_connection()[0])

# 2) 올리기: 암호문만
res = sync.push(c)
vk = sync.crypto_key("view_key")
check("올리기", res["up"] == len(DB["tb_items"]) and res["up"] >= 2, f"{res['up']}행")
row_fields = {k for r in DB["tb_items"].values() for k in r}
check("표에는 id·kind·cipher·nonce·updated_at만", row_fields == {"id", "kind", "cipher", "nonce", "updated_at"})
texts = [r[0] for r in c.execute("select text from messages where length(text)>=12 order by random() limit 300")]
item_texts = [r[0][:30] for r in c.execute("select text from items where status='open' and length(text)>=12 limit 200")]
names = [r[0] for r in c.execute("select name from rooms where length(name)>=4 limit 200")]
raw = "\n".join(BODIES)
check("보낸 요청에 대화 원본 없음", not any(t[:30] in raw for t in texts), f"메시지 {len(texts)}개 대조")
check("보낸 요청에 할 일 평문 없음", not any(t in raw for t in item_texts), f"항목 {len(item_texts)}개 대조")
check("보낸 요청에 방 이름 평문 없음", not any(n in raw for n in names), f"방 {len(names)}개 대조")
dec = {i: sync.open_sealed(vk, r["cipher"], r["nonce"], "tb_items:" + i) for i, r in DB["tb_items"].items()}
check("열쇠로 풀림(요약·방 목록·항목)", "summary" in dec and "rooms" in dec)
its = [d for i, d in dec.items() if i.startswith("it-")]
check("발췌 120자 이내 · 보낸 사람 없음", all(len(d["text"]) <= 120 and "sender" not in d for d in its), f"항목 {len(its)}개")
import datetime as _dt  # noqa: E402
today = _dt.date.today().isoformat()
check("지난 항목 안 올림", all(not d["due_date"] or d["due_date"] >= today for d in its))
try:
    k2 = bytes(32)
    sync.open_sealed(k2, *next((r["cipher"], r["nonce"]) for r in DB["tb_items"].values()), "tb_items:summary")
    check("다른 열쇠로는 안 풀림", False)
except Exception:
    check("다른 열쇠로는 안 풀림", True)
first = next(iter(DB["tb_items"].values()))
try:
    sync.open_sealed(vk, first["cipher"], first["nonce"], "tb_items:다른id")
    check("행 id를 바꿔치기하면 안 풀림(AAD)", False)
except Exception:
    check("행 id를 바꿔치기하면 안 풀림(AAD)", True)
# 옛 행 지우기
DB["tb_items"]["it-oldoldoldoldold"] = {"id": "it-oldoldoldoldold", "kind": "todo", "cipher": "x", "nonce": "y", "updated_at": "z"}
res2 = sync.push(c)
check("원격에 남은 옛 행 지움", "it-oldoldoldoldold" not in DB["tb_items"] and res2["deleted"] == 1)
check("열쇠는 다시 만들지 않음", sync.crypto_key("view_key") == vk)

# 3) 권한(setup.sql 규칙 흉내): 공개 키
def anon(method, path, body=None):
    try:
        sync._req(method, path, PUB, data=json.dumps(body) if body is not None else None)
        return True
    except sync.SyncError:
        return False


check("공개 키: tb_items 읽기 가능", anon("GET", "tb_items?select=id"))
check("공개 키: tb_items 쓰기 불가", not anon("POST", "tb_items", {"id": "x", "kind": "k", "cipher": "c", "nonce": "n"}))
check("공개 키: tb_queue 읽기 불가", not anon("GET", "tb_queue?select=id"))
check("공개 키: tb_queue 수정·삭제 불가", not anon("PATCH", "tb_queue?id=eq.x", {"status": "drafted"}) and not anon("DELETE", "tb_queue?id=eq.x"))
check("공개 키: pending 아닌 상태로 넣기 불가", not anon("POST", "tb_queue", {"cipher": "c", "nonce": "n", "status": "drafted"}))
sql = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "supabase", "setup.sql"), encoding="utf-8").read()
check("setup.sql: RLS 켜기·anon select/insert 정책", sql.count("enable row level security") == 2 and "for select to anon" in sql
      and "for insert to anon" in sql and "status = 'pending'" in sql and "grant select on public.tb_items to anon" in sql)

# 4) 보내기 대기열
qk = sync.crypto_key("queue_key")
room = c.execute("select name from rooms where status='collect' and verified=1 limit 1").fetchone()[0]
def phone_put(obj, key=qk):
    ci, no = sync.seal(key, obj, "tb_queue")
    return anon("POST", "tb_queue", {"cipher": ci, "nonce": no, "status": "pending"})


check("휴대폰: 대기열 넣기", phone_put({"room": room, "text": "[시험] 초안입니다", "made_at": "2026-12-06T21:00"}))
phone_put({"room": "없는방-톡비서시험", "text": "x"})
phone_put({"room": room, "text": "y"}, key=bytes(32))
n = sync.pull(c)
st = {r["status"] for r in DB["tb_queue"].values()}
check("PC: 3개 받음", n == 3, f"{n}")
check("PC: 올바른 1개만 received, 나머지 failed", q("select count(*) from outbox where status='received'") == 1 and
      q("select count(*) from outbox where status='failed'") == 2 and st == {"received", "failed"})
check("PC: 다시 가져와도 중복 없음", sync.pull(c) == 0 and q("select count(*) from outbox") == 3)
oid = c.execute("select id from outbox where status='received'").fetchone()[0]
calls = []
real_put = kakao.put_draft
kakao.put_draft = lambda r, t: (calls.append((r, t)) or (True, "가짜 성공"))
ok1, _ = sync.draft(oid)
ok2, m2 = sync.draft(oid)
check("초안 띄우기 한 번만", ok1 and not ok2 and len(calls) == 1, m2)
check("상태 drafted(PC·원격)", q("select status from outbox where id=?", oid) == "drafted" and DB["tb_queue"][oid]["status"] == "drafted")
check("drafted는 취소 안 됨", not sync.cancel(oid))
kakao.put_draft = real_put

# 5) 카톡 초안 넣기 안전 검사(가짜 카톡 함수)
src = inspect.getsource(kakao.put_draft) + inspect.getsource(kakao.fill_input) + inspect.getsource(kakao._paste)
keys = set(re.findall(r"keybd_event\(([^,]+),", src))
check("초안 코드에 엔터 없음(키는 Ctrl+V뿐)", "VK_RETURN" not in src and "post_key" not in src and "WM_KEYDOWN" not in src
      and "WM_SETTEXT," not in src and keys <= {"win32con.VK_CONTROL", 'ord("V")'}, str(keys))
saved = {k: getattr(kakao, k) for k in ("check_ready", "open_room_safe", "popups", "chat_input", "fill_input", "close_window")}
filled, closed = [], []
kakao.fill_input = lambda inp, t, hw=None: (filled.append(t) or (True, "ok"))
kakao.close_window = lambda h: closed.append(h)
kakao.chat_input = lambda h: 7
def _raise():
    raise kakao.Unsafe("채팅 탭이 열려 있지 않음")
kakao.check_ready = _raise
check("카톡 준비 안 되면 멈춤", not kakao.put_draft("방", "글")[0] and not filled)
kakao.check_ready = lambda: 1
kakao.open_room_safe = lambda name: (0, False)
check("정확한 방을 못 열면 멈춤", not kakao.put_draft("방", "글")[0] and not filled)
import win32gui  # noqa: E402
real_gwt = win32gui.GetWindowText
kakao.open_room_safe = lambda name: (5, True)
win32gui.GetWindowText = lambda h: "다른방"
check("창 제목이 다르면 멈추고 새 창 닫음", not kakao.put_draft("방", "글")[0] and not filled and closed == [5])
win32gui.GetWindowText = lambda h: "방"
kakao.popups = lambda main=None: ["입력칸 창"]
check("위험 창이 있으면 멈춤", not kakao.put_draft("방", "글")[0] and not filled)
kakao.popups = lambda main=None: []
check("모두 괜찮으면 입력창에만 넣음", kakao.put_draft("방", "글")[0] and filled == ["글"])
win32gui.GetWindowText = real_gwt
for k, v in saved.items():
    setattr(kakao, k, v)

# 6) 진짜 RICHEDIT 창(시험용 가짜 창)에 넣기: 비었을 때만
import ctypes  # noqa: E402
import win32api  # noqa: E402
import win32con  # noqa: E402
ctypes.windll.kernel32.LoadLibraryW("Msftedit.dll")
top = win32gui.CreateWindowEx(0, "STATIC", "톡비서 시험 창", win32con.WS_OVERLAPPEDWINDOW, 0, 0, 300, 200, 0, 0, 0, None)
ed = win32gui.CreateWindowEx(0, "RICHEDIT50W", "", win32con.WS_CHILD | win32con.WS_VISIBLE | win32con.ES_MULTILINE, 0, 0, 280, 100, top, 0, 0, None)
check("가짜 창: 입력창 찾음", kakao.chat_input(top) == 0 or kakao.chat_input(top) == ed)  # 숨은 창이면 0
real_paste, real_idle = kakao._paste, kakao._idle_seconds
kakao._paste = lambda hw, inp: (win32api.SendMessage(inp, win32con.WM_PASTE, 0, 0) or True)  # 시험 창은 메시지로 붙여넣기
kakao._idle_seconds = lambda: 10
from talkbiseo import pocbase as _pb  # noqa: E402
clip_before = _pb.clip_get()
okf, mf = kakao.fill_input(ed, "초안 시험")
check("가짜 창: 빈 입력창에 넣음", okf and win32gui.GetWindowText(ed) == "초안 시험", mf)
okf2, mf2 = kakao.fill_input(ed, "덮어쓰기")
check("가짜 창: 쓰던 글이 있으면 안 넣음", not okf2 and win32gui.GetWindowText(ed) == "초안 시험", mf2)
win32gui.SendMessage(ed, win32con.WM_SETTEXT, 0, "메시지 입력")
okp, mp = kakao.fill_input(ed, "안내 글자 위에\n두 줄")
check("가짜 창: 안내 글자('메시지 입력')만 있으면 빈 칸으로 보고 넣음", okp and kakao.read_input(ed).replace("\r", "\n").startswith("안내 글자 위에"), mp)
check("클립보드 되돌림", _pb.clip_get() == clip_before)
kakao._idle_seconds = lambda: 0
win32gui.SendMessage(ed, win32con.WM_SETTEXT, 0, "")
real_time = kakao.time.time
_t = [0]
kakao.time.time = lambda: (_t.__setitem__(0, _t[0] + 5) or _t[0])
okb, mb = kakao.fill_input(ed, "바쁠 때")
kakao.time.time = real_time
check("PC를 계속 쓰면 넣지 않고 멈춤", not okb and "PC를 쓰고" in mb and kakao.read_input(ed) == "", mb)
kakao._paste, kakao._idle_seconds = real_paste, real_idle
win32gui.DestroyWindow(top)

# 7) 화면
cl = web.app.test_client()
for path in ["/send", "/settings", "/"]:
    r = cl.get(path)
    check(f"화면 {path}", r.status_code == 200)
check("토큰 없으면 초안 막힘", cl.post(f"/send/{oid}/draft").status_code == 403)
from talkbiseo import pocbase as _pb2  # noqa: E402
_snap, _ = _pb2.clip_snapshot()
_pb2.clip_set("되돌리기 시험")
_s2, _ = _pb2.clip_snapshot()
_pb2.clip_set("다른 글")
_pb2.clip_restore(_s2)
check("클립보드 전체 되돌리기", _pb2.clip_get() == "되돌리기 시험")
if _snap:
    _pb2.clip_restore(_snap)
c.execute("insert into outbox(id, room, text, status, created, updated) values('ask-test', ?, 'x', 'received', ?, ?)", (room, store.now(), store.now()))
c.commit()
real_unr, real_draft = _pb2.clip_unrestorable, sync.draft
_pb2.clip_unrestorable = lambda: [14]
drafted = []
sync.draft = lambda oid: (drafted.append(oid) or (True, "가짜"))
r1 = cl.post("/send/ask-test/draft", data={"token": web.TOKEN})
check("되돌릴 수 없는 클립보드면 먼저 묻기", "ask=ask-test" in r1.headers.get("Location", "") and not drafted)
check("묻는 상자 표시", "그래도 초안 띄우기" in cl.get("/send?ask=ask-test").get_data(as_text=True))
cl.post("/send/ask-test/draft", data={"token": web.TOKEN, "force": "1"})
check("그래도 진행하면 실행", drafted == ["ask-test"])
_pb2.clip_unrestorable, sync.draft = real_unr, real_draft
check("설정에 동기화 상자", "휴대폰 동기화" in cl.get("/settings").get_data(as_text=True))

c.execute("delete from outbox")
c.commit()
srv.shutdown()
print(f"\n결과: {sum(results)}/{len(results)} 통과")
sys.exit(0 if all(results) else 1)
