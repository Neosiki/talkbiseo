# -*- coding: utf-8 -*-
"""Claude 분석: 사용자가 '허락'한 방만, 지난 분석 이후 새 메시지만 보낸다.
보내기 전에 전화번호·계좌·주민번호·카드번호 같은 숫자를 가린다. 결과는 도구 호출(JSON)로 받는다."""
import datetime as dt
import re

from . import config, store

MODEL = "claude-haiku-5-5"
CRED_TARGET = "TalkBiseo:anthropic"
CONTEXT_BEFORE = 5      # 새 메시지 앞에 붙이는 맥락
CHUNK = 120             # 한 번에 보내는 메시지 수

# ---------- API 키(윈도우 자격 증명 관리자) ----------
def get_key():
    import pywintypes
    import win32cred
    try:
        c = win32cred.CredRead(CRED_TARGET, win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error:
        return ""
    blob = c["CredentialBlob"]
    return (blob.decode("utf-16-le") if isinstance(blob, bytes) else blob) or ""


def set_key(key):
    import win32cred
    key = (key or "").strip()
    if not key:
        return False
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": CRED_TARGET, "UserName": "talkbiseo",
                         "CredentialBlob": key, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                         "Comment": "톡비서 Claude API 키"}, 0)
    return True


def delete_key():
    import pywintypes
    import win32cred
    try:
        win32cred.CredDelete(CRED_TARGET, win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error:
        pass


def key_hint():
    k = get_key()
    return (k[:7] + "…" + k[-4:]) if len(k) > 14 else ("저장됨" if k else "")


# ---------- 가리기 ----------
_MASKS = [
    (re.compile(r"\d{6}\s?-\s?[1-8]\d{6}"), "[주민번호]"),
    (re.compile(r"\d{4}[\s-]\d{4}[\s-]\d{4}[\s-]\d{4}"), "[카드번호]"),
    (re.compile(r"(?:\+82[\s-]?|0)1[016789][\s.-]?\d{3,4}[\s.-]?\d{4}"), "[전화번호]"),
    (re.compile(r"0\d{1,2}[\s.-]\d{3,4}[\s.-]\d{4}"), "[전화번호]"),
    (re.compile(r"\d{2,6}(?:-\d{2,6}){2,4}"), "[계좌번호]"),
    (re.compile(r"(?<![\d,.])\d{9,}(?![\d,.])"), "[숫자]"),
]


def mask(text):
    s = text or ""
    for rx, rep in _MASKS:
        s = rx.sub(rep, s)
    return s


# ---------- 하루 호출 한도 ----------
def _calls_key():
    return "ai_calls:" + dt.date.today().isoformat()


def calls_today(con):
    return int(store.meta_get(con, _calls_key(), "0") or 0)


def _count_call(con):
    store.meta_set(con, _calls_key(), str(calls_today(con) + 1))
    con.commit()


# ---------- 요청 ----------
TOOL = {
    "name": "record_items",
    "description": "대화에서 찾은 할 일·약속·일정 후보를 기록한다. 찾은 것이 없으면 items를 빈 목록으로.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {"items": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["kind", "text", "due_date", "due_time", "place", "source_index", "confidence"],
            "properties": {
                "kind": {"type": "string", "enum": ["request", "promise", "event"]},
                "text": {"type": "string", "description": "무엇을 해야 하는지 한 줄(한국어)"},
                "due_date": {"type": ["string", "null"], "description": "YYYY-MM-DD, 없으면 null"},
                "due_time": {"type": ["string", "null"], "description": "HH:MM(24시간), 없으면 null"},
                "place": {"type": "string", "description": "장소, 없으면 빈 문자열"},
                "source_index": {"type": "integer", "description": "근거 메시지 번호 [n]"},
                "confidence": {"type": "number", "description": "0~1"},
            }}}},
    },
}

SYSTEM = """당신은 한국어 카카오톡 대화에서 할 일과 일정을 뽑는 비서입니다.
- request: 다른 사람이 '나'에게 부탁·요청한 일(나를 부르거나 1:1 대화면 확실).
- promise: '나'가 남에게 하겠다고 약속한 일.
- event: 날짜(와 시간)가 정해진 만남·회의·행사 등 일정.
- 이미 끝난 일, 농담, 인사, 광고는 넣지 마세요. 날짜는 각 메시지의 날짜를 기준으로 실제 날짜로 바꾸세요.
- [n] 번호 중 '새 메시지' 표시가 있는 것만 근거로 쓰세요. 앞의 맥락 메시지는 참고만.
- 결과는 반드시 record_items 도구로 한 번에 기록하세요."""


def _client(key):
    import anthropic
    return anthropic.Anthropic(api_key=key, max_retries=2, timeout=60.0)


def test_connection(key=None):
    """(성공 여부, 안내 문구). 아주 짧은 요청 1회."""
    import anthropic
    key = key or get_key()
    if not key:
        return False, "API 키가 없습니다."
    try:
        _client(key).messages.create(model=MODEL, max_tokens=16, messages=[{"role": "user", "content": "ping"}])
        return True, "연결됐습니다."
    except anthropic.AuthenticationError:
        return False, "키가 맞지 않습니다(인증 실패)."
    except anthropic.PermissionDeniedError:
        return False, "이 키로는 이 모델을 쓸 권한이 없습니다."
    except anthropic.RateLimitError:
        return False, "요청이 너무 많습니다. 잠시 뒤 다시 해 보세요."
    except anthropic.APIStatusError as e:
        return False, f"API 오류({e.status_code})."
    except anthropic.APIConnectionError:
        return False, "인터넷 연결을 확인해 주세요."


def build_prompt(rows, new_from, me, room_name):
    lines = []
    for i, r in enumerate(rows):
        tag = "새 메시지" if i >= new_from else "맥락"
        lines.append(f"[{i}] ({tag}) {r['at'].replace('T', ' ')} {mask(r['sender'])}: {mask(r['text'])}")
    return f"나의 이름: {me or '(모름)'}\n방: {mask(room_name)}\n\n" + "\n".join(lines)


def call_claude(client, prompt):
    """도구 입력(items 목록)을 돌려준다."""
    resp = client.messages.create(
        model=MODEL, max_tokens=4000, system=SYSTEM, tools=[TOOL], tool_choice={"type": "auto"},
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": prompt}])
    if resp.stop_reason == "refusal":
        return []
    for b in resp.content:
        if b.type == "tool_use" and b.name == "record_items":
            return list((b.input or {}).get("items") or [])
    return []


def _valid(it, n):
    if it.get("kind") not in ("request", "promise", "event"):
        return False
    if not isinstance(it.get("source_index"), int) or not (0 <= it["source_index"] < n):
        return False
    for k, rx in (("due_date", r"\d{4}-\d{2}-\d{2}"), ("due_time", r"\d{2}:\d{2}")):
        if it.get(k) and not re.fullmatch(rx, str(it[k])):
            it[k] = None
    return bool((it.get("text") or "").strip())


def analyze_room(con, client, room, me, limit):
    """한 방 분석. 새 항목 수. 한도에 걸리면 'limit'."""
    from . import extract
    st = con.execute("select last_rowid from ai_rooms where room_id=?", (room["id"],)).fetchone()
    last = st[0] if st else 0
    new_rows = con.execute("select rowid, at, sender, text from messages where room_id=? and rowid>? order by at, rowid",
                           (room["id"], last)).fetchall()
    added = 0
    for s in range(0, len(new_rows), CHUNK):
        if calls_today(con) >= limit:
            return added, "limit"
        part = new_rows[s:s + CHUNK]
        ctx = con.execute("select rowid, at, sender, text from messages where room_id=? and at<=? and rowid not in "
                          f"({','.join(str(r[0]) for r in part)}) order by at desc, rowid desc limit ?",
                          (room["id"], part[0]["at"], CONTEXT_BEFORE)).fetchall()[::-1]
        rows = list(ctx) + list(part)
        _count_call(con)
        items = call_claude(client, build_prompt(rows, len(ctx), me, room["name"]))
        good = []
        for it in items:
            if not _valid(it, len(rows)) or it["source_index"] < len(ctx):
                continue
            src = rows[it["source_index"]]
            good.append({"kind": it["kind"], "text": it["text"].strip()[:200], "due_date": it.get("due_date"),
                         "due_time": it.get("due_time"), "place": it.get("place") or "", "room_id": room["id"],
                         "msg_rowid": src["rowid"], "msg_at": src["at"], "sender": src["sender"],
                         "confidence": round(min(0.99, max(0.3, float(it.get("confidence") or 0.8))), 2),
                         "key": f"{it['kind']}|{room['id']}|{src['rowid']}|{re.sub(r'[^가-힣A-Za-z0-9]', '', it['text'])[:30]}"})
        added += extract.save_items(con, good, "ai")
        merge(con, room["id"], [r["rowid"] for r in part], good)
        con.execute("insert into ai_rooms(room_id, allowed, last_rowid, last_at) values(?,1,?,?) on conflict(room_id) do update "
                    "set last_rowid=excluded.last_rowid, last_at=excluded.last_at",
                    (room["id"], max(r["rowid"] for r in part), store.now()))
        con.commit()
    return added, ""


def merge(con, room_id, rowids, ai_items):
    """AI 결과 우선: 같은 메시지·같은 종류의 '규칙' 항목은 지우고, 규칙에만 있는 것은 신뢰도를 낮춰 남긴다."""
    if not rowids:
        return
    ai_pairs = {(it["msg_rowid"], it["kind"]) for it in ai_items}
    q = ",".join(str(int(r)) for r in rowids)
    for r in con.execute(f"select id, msg_rowid, kind, confidence from items where source='rule' and status='open' "
                         f"and room_id=? and msg_rowid in ({q})", (room_id,)).fetchall():
        if (r["msg_rowid"], r["kind"]) in ai_pairs:
            con.execute("delete from items where id=?", (r["id"],))
        else:
            con.execute("update items set confidence=?, updated=? where id=?",
                        (round(min(r["confidence"], 0.35), 2), store.now(), r["id"]))


def run(con, client=None):
    """허락한 방을 분석. 키가 없으면 건너뜀(규칙만)."""
    rooms = con.execute("select r.id, r.name from rooms r join ai_rooms a on a.room_id=r.id "
                        "where a.allowed=1 and r.status<>'exclude'").fetchall()
    if not rooms:
        return {"skipped": "허락한 방 없음"}
    if client is None:
        key = get_key()
        if not key:
            return {"skipped": "API 키 없음(규칙만 사용)"}
        client = _client(key)
    limit = int(config.load().get("ai_daily_limit", 50))
    from . import extract
    me = extract.my_name(con)
    total, note = 0, ""
    for room in rooms:
        n, why = analyze_room(con, client, room, me, limit)
        total += n
        if why == "limit":
            note = f"하루 한도 {limit}회에 닿아 멈춤"
            break
    return {"rooms": len(rooms), "new": total, "calls_today": calls_today(con), "note": note}
