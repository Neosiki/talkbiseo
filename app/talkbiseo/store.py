# -*- coding: utf-8 -*-
"""저장소: SQLite(+SQLCipher 암호화) + FTS5(trigram) 통합 검색."""
import base64
import datetime as dt
import hashlib
import os
import secrets
import threading

from . import config

DB_PATH = os.path.join(config.DATA, "talkbiseo.db")
CRED_TARGET = "TalkBiseo:dbkey"

try:
    from sqlcipher3 import dbapi2 as sqlite
    ENCRYPTED = True
except Exception:  # SQLCipher가 없으면 평문
    import sqlite3 as sqlite
    ENCRYPTED = False

_key = None
_klock = threading.Lock()


def _get_key():
    """윈도우 자격 증명 관리자에 보관한 DB 열쇠. 없으면 새로 만든다."""
    global _key
    with _klock:
        if _key:
            return _key
        import pywintypes
        import win32cred
        try:
            c = win32cred.CredRead(CRED_TARGET, win32cred.CRED_TYPE_GENERIC)
            blob = c["CredentialBlob"]
            _key = blob.decode("utf-16-le") if isinstance(blob, bytes) else blob
        except pywintypes.error as e:
            # 열쇠를 새로 만드는 것은 '열쇠가 정말 없고(1168) 저장소 파일도 없을 때'뿐.
            # 그 밖의 오류에서 새로 만들면 기존 저장소를 영영 못 연다(덮어쓰기 사고 방지).
            if e.winerror != 1168:
                raise RuntimeError(f"저장소 열쇠를 읽지 못함(오류 {e.winerror}). 새 열쇠를 만들지 않고 멈춥니다.")
            if os.path.exists(DB_PATH):
                raise RuntimeError("저장소 파일은 있는데 열쇠가 없습니다. 설정의 복구 코드로 열쇠를 되살려야 합니다.")
            _key = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
            win32cred.CredWrite({
                "Type": win32cred.CRED_TYPE_GENERIC, "TargetName": CRED_TARGET, "UserName": "talkbiseo",
                "CredentialBlob": _key, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                "Comment": "톡비서 PC 저장소 열쇠"}, 0)
        return _key


def restore_key(code):
    """복구 코드로 열쇠 되살리기. 그 열쇠로 저장소가 실제로 열릴 때만 저장한다."""
    global _key
    k = (code or "").replace("-", "").replace(" ", "").strip().upper()
    if not k or not ENCRYPTED:
        return False
    try:
        c = sqlite.connect(DB_PATH)
        c.execute(f"pragma key='{k}'")
        c.execute("select count(*) from sqlite_master").fetchone()
        c.close()
    except Exception:
        return False
    import win32cred
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": CRED_TARGET, "UserName": "talkbiseo",
                         "CredentialBlob": k, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                         "Comment": "톡비서 PC 저장소 열쇠"}, 0)
    with _klock:
        _key = k
    return True


def recovery_code():
    k = _get_key()
    return "-".join(k[i:i + 4] for i in range(0, len(k), 4))


def connect():
    con = sqlite.connect(DB_PATH, timeout=30, check_same_thread=False)
    if ENCRYPTED:
        con.execute(f"pragma key='{_get_key()}'")
    con.row_factory = sqlite.Row
    con.execute("pragma journal_mode=wal")
    con.execute("pragma foreign_keys=on")
    return con


SCHEMA = """
create table if not exists rooms(
  id integer primary key,
  name text unique not null,        -- 실제 창 제목(확인 전이면 OCR 이름)
  ocr_name text,                    -- 목록 OCR로 읽은 이름
  verified integer default 0,       -- 실제 창 제목으로 확인됨
  source text default 'ocr',        -- ocr / manual
  status text default 'collect',    -- collect / exclude / quiet
  list_when text, list_order integer,
  last_msg_at text, my_last_at text, last_collected text,
  msg_count integer default 0,
  fail_kind text, fail_count integer default 0,
  updated text
);
create table if not exists messages(
  id text primary key, room_id integer references rooms(id) on delete cascade,
  at text, sender text, text text, collected text
);
create index if not exists ix_msg_room_at on messages(room_id, at);
create index if not exists ix_msg_at on messages(at);
create virtual table if not exists msg_fts using fts5(text, sender, content='messages', content_rowid='rowid', tokenize='trigram');
create trigger if not exists msg_ai after insert on messages begin
  insert into msg_fts(rowid, text, sender) values (new.rowid, new.text, new.sender);
end;
create trigger if not exists msg_ad after delete on messages begin
  insert into msg_fts(msg_fts, rowid, text, sender) values('delete', old.rowid, old.text, old.sender);
end;
create table if not exists runs(
  id integer primary key, started text, ended text, trigger text,
  planned integer default 0, rooms_done integer default 0, new_msgs integer default 0,
  failed integer default 0, status text, note text
);
create table if not exists meta(k text primary key, v text);
-- 2단계: 할 일(request/promise)·일정 후보(event). status: open/done/ignored/calendar
create table if not exists items(
  id integer primary key, key text unique, kind text, text text,
  due_date text, due_time text, place text,
  room_id integer, msg_rowid integer, msg_at text, sender text,
  confidence real, source text, status text default 'open', created text, updated text
);
create index if not exists ix_items_kind on items(kind, status, due_date);
-- 방마다 Claude 분석 허락(기본 꺼짐)과 마지막으로 분석한 메시지
create table if not exists ai_rooms(room_id integer primary key, allowed integer default 0, last_rowid integer default 0, last_at text);
-- 3단계: 휴대폰에서 온 보내기 초안(풀어 둔 것). status: received/drafting/drafted/cancelled/failed
create table if not exists outbox(id text primary key, room text, text text, status text, note text, created text, updated text);
"""


def init():
    con = connect()
    con.executescript(SCHEMA)
    con.commit()
    con.close()


def now():
    return dt.datetime.now().isoformat(timespec="seconds")


def meta_get(con, k, default=None):
    r = con.execute("select v from meta where k=?", (k,)).fetchone()
    return r[0] if r else default


def meta_set(con, k, v):
    con.execute("insert into meta(k,v) values(?,?) on conflict(k) do update set v=excluded.v", (k, v))


# ---------- 방 ----------
def upsert_ocr_room(con, ocr_name, when, order):
    """OCR로 읽은 방을 반영. 이미 같은 OCR 이름(또는 같은 실제 이름)이 있으면 목록 정보만 갱신."""
    r = con.execute("select id from rooms where ocr_name=? or name=?", (ocr_name, ocr_name)).fetchone()
    if r:
        con.execute("update rooms set list_when=?, list_order=?, updated=? where id=?", (when, order, now(), r[0]))
        return r[0]
    cur = con.execute("insert into rooms(name, ocr_name, source, list_when, list_order, updated) values(?,?,?,?,?,?)",
                      (ocr_name, ocr_name, "ocr", when, order, now()))
    return cur.lastrowid


def add_manual(con, name):
    r = con.execute("select id from rooms where name=?", (name,)).fetchone()
    if r:
        con.execute("update rooms set source='manual', verified=1 where id=?", (r[0],))
        return r[0]
    return con.execute("insert into rooms(name, source, verified, updated) values(?,?,1,?)",
                       (name, "manual", now())).lastrowid


def set_verified_name(con, room_id, title):
    """OCR 이름 → 실제 창 제목. 같은 제목의 방이 이미 있으면 합친다."""
    other = con.execute("select id from rooms where name=? and id<>?", (title, room_id)).fetchone()
    if other:
        src = con.execute("select ocr_name, list_when, list_order from rooms where id=?", (room_id,)).fetchone()
        con.execute("update rooms set ocr_name=coalesce(?, ocr_name), list_when=coalesce(list_when, ?), "
                    "list_order=coalesce(list_order, ?), verified=1 where id=?",
                    (src["ocr_name"], src["list_when"], src["list_order"], other[0]))
        con.execute("update messages set room_id=? where room_id=?", (other[0], room_id))
        con.execute("delete from rooms where id=?", (room_id,))
        return other[0]
    con.execute("update rooms set name=?, verified=1, fail_kind=null, fail_count=0 where id=?", (title, room_id))
    return room_id


def save_messages(con, room_id, msgs):
    """중복 없이 새 메시지만 저장. 새로 들어간 개수. (같은 분·같은 사람·같은 글은 순번으로 구분)"""
    ts, new, seen = now(), 0, {}
    for m in msgs:
        key = f"{room_id}|{m['at']}|{m['sender']}|{m['text']}"
        seen[key] = seen.get(key, 0) + 1
        mid = hashlib.sha1(f"{key}|{seen[key]}".encode("utf-8")).hexdigest()
        cur = con.execute("insert or ignore into messages(id, room_id, at, sender, text, collected) values(?,?,?,?,?,?)",
                          (mid, room_id, m["at"], m["sender"], m["text"], ts))
        new += cur.rowcount
    return new


def refresh_room_stats(con, room_id, my_name):
    r = con.execute("select max(at), count(*) from messages where room_id=?", (room_id,)).fetchone()
    mine = con.execute("select max(at) from messages where room_id=? and sender=?", (room_id, my_name)).fetchone()[0] \
        if my_name else None
    con.execute("update rooms set last_msg_at=?, msg_count=?, my_last_at=? where id=?", (r[0], r[1], mine, room_id))


# ---------- 검색 ----------
def search(con, q, limit=200):
    q = (q or "").strip()
    if not q:
        return []
    if len(q) >= 3:
        phrase = '"' + q.replace('"', '""') + '"'
        sql = ("select m.rowid as rid, m.room_id, r.name as room, m.at, m.sender, m.text from msg_fts f "
               "join messages m on m.rowid=f.rowid join rooms r on r.id=m.room_id "
               "where msg_fts match ? order by m.at desc limit ?")
        return con.execute(sql, (phrase, limit)).fetchall()
    like = "%" + q.replace("%", "\\%").replace("_", "\\_") + "%"
    sql = ("select m.rowid as rid, m.room_id, r.name as room, m.at, m.sender, m.text from messages m "
           "join rooms r on r.id=m.room_id where m.text like ? escape '\\' or m.sender like ? escape '\\' "
           "order by m.at desc limit ?")
    return con.execute(sql, (like, like, limit)).fetchall()
