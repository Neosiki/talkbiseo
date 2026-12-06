# -*- coding: utf-8 -*-
"""3단계: 휴대폰 동기화(Supabase 경유). 올리는 것은 모두 AES-256-GCM 암호문뿐이고, 대화 원본은 올리지 않는다.

PC → 휴대폰 (tb_items, PC가 비밀 키로 씀 · 휴대폰은 공개 키로 읽기만)
  id 'summary'      오늘 요약 숫자
  id 'rooms'        보내기 대상으로 고를 수 있는 방 이름 목록(수집 중인 방)
  id 'it-<해시>'    화면에 보이는 할 일·일정 후보(지난 것 제외, 출처 방 이름, 발췌 120자 이내)
  암호화: view_key, nonce 12바이트, AAD = 'tb_items:' + id. cipher·nonce는 base64.
휴대폰 → PC (tb_queue, 휴대폰은 넣기만 · PC가 비밀 키로 가져감)
  평문 JSON {"room": 방 이름, "text": 보낼 글, "made_at": ISO 시각}
  암호화: queue_key, nonce 12바이트, AAD = 'tb_queue'.
  상태: pending → received(PC가 받음) → drafted(카톡 입력창에 초안 넣음) / cancelled / failed
PC는 초안을 카톡 입력창에 넣기만 하고 엔터(전송)는 절대 누르지 않는다. 사용자가 PC에서 직접 보낸다.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import threading
import time

import requests

from . import config, store

DEFAULT_URL = ""  # 설정 화면에서 내 Supabase 주소를 넣으세요
CRED = {"publishable": "TalkBiseo:supabase_publishable", "secret": "TalkBiseo:supabase_secret",
        "view_key": "TalkBiseo:view_key", "queue_key": "TalkBiseo:queue_key"}
EXCERPT = 120
TIMEOUT = 10
_lock = threading.Lock()
_poll_started = False


# ---------- 자격 증명 관리자 ----------
def _cred_get(name):
    import pywintypes
    import win32cred
    try:
        c = win32cred.CredRead(CRED[name], win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error:
        return ""
    b = c["CredentialBlob"]
    return b.decode("utf-16-le") if isinstance(b, bytes) else (b or "")


def _cred_set(name, value):
    import win32cred
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": CRED[name], "UserName": "talkbiseo",
                         "CredentialBlob": value, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE}, 0)


def _cred_del(name):
    import pywintypes
    import win32cred
    try:
        win32cred.CredDelete(CRED[name], win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error:
        pass


def set_api_key(which, value):
    value = (value or "").strip()
    if which not in ("publishable", "secret") or not value:
        return False
    _cred_set(which, value)
    return True


def delete_api_keys():
    _cred_del("publishable")
    _cred_del("secret")


def api_key(which):
    return _cred_get(which)


def key_hint(which):
    k = _cred_get(which)
    return (k[:15] + "…" + k[-4:]) if len(k) > 24 else ("저장됨" if k else "")


def crypto_key(name):
    """view_key / queue_key (32바이트). 없을 때만 새로 만든다(이미 있으면 절대 바꾸지 않음)."""
    v = _cred_get(name)
    if v:
        return base64.b64decode(v)
    raw = os.urandom(32)
    _cred_set(name, base64.b64encode(raw).decode())
    if base64.b64decode(_cred_get(name)) != raw:
        raise RuntimeError("열쇠 저장 확인 실패")
    return raw


def rotate_phone_keys():
    """휴대폰 열쇠가 샜을 때: 두 열쇠를 새로 만들고(옛 열쇠로 잠긴 건 더는 안 풀림), 켜져 있으면 다시 올림."""
    for name in ("view_key", "queue_key"):
        raw = os.urandom(32)
        _cred_set(name, base64.b64encode(raw).decode())
        if base64.b64decode(_cred_get(name)) != raw:
            raise RuntimeError("열쇠 저장 확인 실패")
    if _cred_get("secret"):
        return push()
    return None


def crypto_key_text(name):
    """휴대폰(피클)에 옮겨 넣을 열쇠 글자(base64). 화면에서 사용자가 직접 볼 때만 씀."""
    crypto_key(name)
    return _cred_get(name)


# ---------- 암호화 ----------
def seal(key, obj, aad):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, json.dumps(obj, ensure_ascii=False).encode("utf-8"), aad.encode())
    return base64.b64encode(ct).decode(), base64.b64encode(nonce).decode()


def open_sealed(key, cipher, nonce, aad):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    pt = AESGCM(key).decrypt(base64.b64decode(nonce), base64.b64decode(cipher), aad.encode())
    return json.loads(pt.decode("utf-8"))


# ---------- Supabase REST ----------
class SyncError(Exception):
    pass


def base_url():
    return (config.load().get("supabase_url") or DEFAULT_URL).rstrip("/")


def _req(method, path, key, **kw):
    """key: 'secret' | 'publishable' 또는 키 글자. 새 키는 apikey 헤더로만 보낸다(JWT 아님)."""
    k = _cred_get(key) if key in ("secret", "publishable") else key
    if not k:
        raise SyncError("키 없음")
    h = {"apikey": k, "Content-Type": "application/json"}
    h.update(kw.pop("headers", {}))
    try:
        r = requests.request(method, base_url() + "/rest/v1/" + path, headers=h, timeout=TIMEOUT, **kw)
    except requests.RequestException as e:
        raise SyncError(f"연결 실패({type(e).__name__})")
    if r.status_code >= 300:
        code = ""
        try:
            code = r.json().get("code", "")
        except ValueError:
            pass
        if r.status_code == 404 or code in ("42P01", "PGRST205"):
            raise SyncError("표 없음: setup.sql을 먼저 실행하세요")
        if r.status_code in (401, 403):
            raise SyncError(f"키 거부({r.status_code})")
        raise SyncError(f"서버 오류({r.status_code} {code})")
    return r


def test_connection():
    """(ok, 메시지). 비밀 키로 두 표 확인 + 공개 키로 tb_items 읽기."""
    if not _cred_get("secret") or not _cred_get("publishable"):
        return False, "Publishable key와 Secret key를 모두 넣어 주세요"
    try:
        _req("GET", "tb_items?select=id&limit=1", "secret")
        _req("GET", "tb_queue?select=id&limit=1", "secret")
        _req("GET", "tb_items?select=id&limit=1", "publishable")
    except SyncError as e:
        return False, str(e)
    return True, "연결 성공(두 표 확인)"


# ---------- 올릴 내용 만들기 ----------
def _item_id(view_key, iid):
    return "it-" + hmac.new(view_key, f"item:{iid}".encode(), hashlib.sha256).hexdigest()[:16]


def build_payload(con):
    """[(id, kind, 평문 dict)]. 대화 원본·보낸 사람 이름은 넣지 않는다(할 일 발췌 120자만)."""
    vk = crypto_key("view_key")
    today = dt.date.today().isoformat()
    q = lambda s, *a: con.execute(s, a).fetchone()[0]  # noqa: E731
    show = "(i.confidence>=0.5 or i.source='manual')"
    rows = con.execute(
        "select i.id, i.kind, i.text, i.due_date, i.due_time, i.place, i.source, r.name room from items i "
        f"left join rooms r on r.id=i.room_id where i.status='open' and {show} and (i.due_date is null or i.due_date>=?) "
        "order by (i.due_date is null), i.due_date, i.due_time limit 200", (today,)).fetchall()
    out = []
    for r in rows:
        txt = r["text"] or ""
        out.append((_item_id(vk, r["id"]), "todo" if r["kind"] in ("request", "promise") else "plan", {
            "kind": r["kind"], "text": txt if len(txt) <= EXCERPT else txt[:EXCERPT - 1] + "…",
            "due_date": r["due_date"], "due_time": r["due_time"], "place": r["place"] or "",
            "room": r["room"] or "", "source": r["source"]}))
    summary = {
        "date": today, "synced_at": store.now(),
        "msgs_today": q("select count(*) from messages where substr(at,1,10)=?", today),
        "rooms_today": q("select count(distinct room_id) from messages where substr(at,1,10)=?", today),
        "todo": sum(1 for o in out if o[1] == "todo"), "plan": sum(1 for o in out if o[1] == "plan"),
        "last_collect": q("select max(ended) from runs where status in ('완료','중단')"),
    }
    rooms = [r[0] for r in con.execute("select name from rooms where status='collect' and verified=1 order by "
                                       "coalesce(my_last_at, last_msg_at) desc limit 500").fetchall()]
    out.append(("summary", "summary", summary))
    out.append(("rooms", "rooms", {"rooms": rooms}))
    return out


def push(con=None):
    """올리기: 현재 내용으로 upsert하고 원격에 남은 옛 행은 지운다. {'up': n, 'deleted': n}."""
    own = con is None
    con = con or store.connect()
    try:
        vk = crypto_key("view_key")
        payload = build_payload(con)
        rows = []
        for iid, kind, obj in payload:
            c, n = seal(vk, obj, "tb_items:" + iid)
            rows.append({"id": iid, "kind": kind, "cipher": c, "nonce": n, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()})
        for i in range(0, len(rows), 50):
            _req("POST", "tb_items?on_conflict=id", "secret", data=json.dumps(rows[i:i + 50]),
                 headers={"Prefer": "resolution=merge-duplicates,return=minimal"})
        remote = [r["id"] for r in _req("GET", "tb_items?select=id", "secret").json()]
        keep = {r["id"] for r in rows}
        old = [x for x in remote if x not in keep]
        for i in range(0, len(old), 50):
            _req("DELETE", "tb_items?id=in.(" + ",".join(old[i:i + 50]) + ")", "secret")
        store.meta_set(con, "sync_at", store.now())
        store.meta_set(con, "sync_error", "")
        con.commit()
        return {"up": len(rows), "deleted": len(old)}
    except SyncError as e:
        store.meta_set(con, "sync_error", str(e))
        con.commit()
        raise
    finally:
        if own:
            con.close()


# ---------- 보내기 대기열 ----------
def _set_remote(qid, status):
    _req("PATCH", f"tb_queue?id=eq.{qid}", "secret",
         data=json.dumps({"status": status, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()}),
         headers={"Prefer": "return=minimal"})


def allowed_rooms(con):
    return {r[0] for r in con.execute("select name from rooms where status='collect' and verified=1")}


def pull(con=None):
    """pending을 가져와 풀고 PC 'outbox'에 넣는다(실행은 사용자가 PC에서 버튼을 눌러야 함). 받은 수."""
    own = con is None
    con = con or store.connect()
    try:
        qk = crypto_key("queue_key")
        rows = _req("GET", "tb_queue?select=id,cipher,nonce,created_at&status=eq.pending&order=created_at&limit=20",
                    "secret").json()
        ok_rooms = allowed_rooms(con)
        n = 0
        for r in rows:
            if con.execute("select 1 from outbox where id=?", (r["id"],)).fetchone():
                _set_remote(r["id"], "received")  # 이미 받은 것: 다시 실행하지 않음
                continue
            try:
                obj = open_sealed(qk, r["cipher"], r["nonce"], "tb_queue")
                room, text = str(obj.get("room", "")), str(obj.get("text", ""))
                bad = "" if room in ok_rooms else "보낼 수 있는 방 목록에 없음"
                if not text.strip() or len(text) > 2000:
                    bad = bad or "글이 비었거나 너무 김"
            except Exception:
                room, text, bad = "", "", "풀 수 없음(열쇠 다름)"
            con.execute("insert into outbox(id, room, text, status, note, created, updated) values(?,?,?,?,?,?,?)",
                        (r["id"], room, text, "failed" if bad else "received", bad, store.now(), store.now()))
            con.commit()
            _set_remote(r["id"], "failed" if bad else "received")
            n += 1
        store.meta_set(con, "pull_at", store.now())
        con.commit()
        return n
    finally:
        if own:
            con.close()


def draft(oid):
    """outbox 하나를 카톡 입력창에 초안으로 넣는다(엔터 없음). (ok, 메시지). 같은 id는 한 번만."""
    from . import collector, kakao
    if not _lock.acquire(blocking=False):
        return False, "다른 초안을 넣는 중"
    con = store.connect()
    try:
        cur = con.execute("update outbox set status='drafting', updated=? where id=? and status='received'", (store.now(), oid))
        con.commit()
        if cur.rowcount != 1:
            return False, "이미 처리했거나 없는 항목"
        row = con.execute("select room, text from outbox where id=?", (oid,)).fetchone()
        if row["room"] not in allowed_rooms(con):
            ok, msg = False, "보낼 수 있는 방 목록에 없음"
        elif not collector.STATE.lock.acquire(blocking=False):
            con.execute("update outbox set status='received', updated=? where id=?", (store.now(), oid))
            con.commit()
            return False, "수집 중이라 잠시 뒤에 다시 눌러 주세요"
        else:
            try:
                ok, msg = kakao.put_draft(row["room"], row["text"])
            except Exception as e:
                ok, msg = False, f"{type(e).__name__}: {e}"
            finally:
                collector.STATE.lock.release()
        st = "drafted" if ok else "failed"
        con.execute("update outbox set status=?, note=?, updated=? where id=?", (st, msg, store.now(), oid))
        con.commit()
        try:
            _set_remote(oid, st)
        except SyncError:
            pass
        return ok, msg
    finally:
        con.close()
        _lock.release()


def cancel(oid):
    con = store.connect()
    try:
        cur = con.execute("update outbox set status='cancelled', updated=? where id=? and status in ('received','failed')",
                          (store.now(), oid))
        con.commit()
        if cur.rowcount:
            try:
                _set_remote(oid, "cancelled")
            except SyncError:
                pass
        return bool(cur.rowcount)
    finally:
        con.close()


# ---------- 켜기·자동 ----------
def enabled():
    return bool(config.load().get("sync_enabled")) and bool(_cred_get("secret"))


def after_extract():
    """정리가 끝날 때마다(켜져 있으면) 올리기. 실패해도 조용히 기록만."""
    if not enabled():
        return
    try:
        push()
    except Exception:
        pass


def poll_loop(interval=30):
    while True:
        time.sleep(interval)
        if not enabled():
            continue
        try:
            pull()
        except Exception as e:
            try:
                con = store.connect()
                store.meta_set(con, "sync_error", f"대기열: {e}")
                con.commit()
                con.close()
            except Exception:
                pass


def start_poll():
    global _poll_started
    if not _poll_started:
        _poll_started = True
        threading.Thread(target=poll_loop, daemon=True).start()
