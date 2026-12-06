# -*- coding: utf-8 -*-
"""2단계 시험(복사한 저장소에서): 규칙 추출을 실제 데이터에 돌려 숫자만 출력 / 가짜 Claude 응답으로 AI 흐름 /
화면 메뉴가 모두 열리는지. 대화 내용·방 이름·사람 이름은 출력하지 않는다.
사용: TALKBISEO_DATA=<복사본 폴더> python tests/stage2_test.py"""
import os
import sys
import time
import types

assert os.environ.get("TALKBISEO_DATA"), "복사본 폴더(TALKBISEO_DATA)에서만 돌립니다"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from talkbiseo import extract, extract_ai, store, web  # noqa: E402

results = []


def check(label, ok, extra=""):
    results.append(ok)
    print(("통과 " if ok else "실패 ") + label, extra)


store.init()
c = store.connect()
c.execute("delete from items")
c.execute("delete from ai_rooms")
store.meta_set(c, "rules_rowid", "0")
c.commit()

# 1) 실제 데이터에 규칙 추출(숫자만)
t0 = time.time()
counts = extract.run_rules(c, full=True)
q = lambda s, *a: c.execute(s, a).fetchone()[0]  # noqa: E731
n_req = q("select count(*) from items where kind='request'")
n_pro = q("select count(*) from items where kind='promise'")
n_ev = q("select count(*) from items where kind='event'")
n_rooms = q("select count(distinct room_id) from items")
n_msgs = q("select count(*) from messages")
print(f"규칙 추출: 메시지 {n_msgs}개 → 요청받은 일 {n_req}, 약속한 일 {n_pro}, 일정 후보 {n_ev}, 방 {n_rooms}곳, {time.time() - t0:.2f}초")
print("  기한 있는 할 일:", q("select count(*) from items where kind in ('request','promise') and due_date is not null"),
      "| 시간까지 있는 일정:", q("select count(*) from items where kind='event' and due_time is not null"),
      "| 신뢰도 0.6 이상:", q("select count(*) from items where confidence>=0.6"))
again = extract.run_rules(c)
check("다시 돌려도 새 항목 없음(중복 없음)", not again)

# 2) 가짜 Claude 응답으로 AI 흐름
rid = c.execute("select room_id from messages group by room_id order by count(*) desc limit 1").fetchone()[0]
c.execute("insert into ai_rooms(room_id, allowed, last_rowid) values(?,1,0)", (rid,))
c.commit()
sent = []


class FakeMessages:
    def create(self, **kw):
        sent.append(kw)
        prompt = kw["messages"][0]["content"]
        lines = [ln for ln in prompt.splitlines() if ln.startswith("[")]
        idx = len(lines) - 1  # 마지막(새) 메시지를 근거로
        ctx = next((i for i, ln in enumerate(lines) if "(맥락)" in ln), 999)  # 맥락 메시지(없으면 범위 밖 번호)
        tool = types.SimpleNamespace(type="tool_use", name="record_items", input={"items": [
            {"kind": "request", "text": "가짜 요청 항목", "due_date": "2026-12-31", "due_time": None, "place": "",
             "source_index": idx, "confidence": 0.9},
            {"kind": "event", "text": "가짜 일정", "due_date": "2026-12-20", "due_time": "15:00", "place": "어딘가",
             "source_index": ctx, "confidence": 0.8},        # 맥락 메시지 또는 없는 번호 → 버려야 함
            {"kind": "nonsense", "text": "x", "due_date": None, "due_time": None, "place": "", "source_index": 0,
             "confidence": 0.5}]})                            # 잘못된 종류 → 버려야 함
        return types.SimpleNamespace(stop_reason="tool_use", content=[tool])


fake = types.SimpleNamespace(messages=FakeMessages())
before_rule = q("select count(*) from items where source='rule' and room_id=?", rid)
res = extract_ai.run(c, client=fake)
calls = len(sent)
check("AI: 허락한 방만 호출", calls >= 1 and res.get("rooms") == 1, f"호출 {calls}회")
check("AI: 모델 이름", all(s["model"] == "claude-haiku-5-5" for s in sent))
check("AI: 도구 스키마로 받음", all(s["tools"][0]["name"] == "record_items" for s in sent))
n_ai = q("select count(*) from items where source='ai'")
check("AI: 근거가 '새 메시지'인 올바른 항목만 저장", n_ai == calls and q("select count(*) from items where source='ai' and kind<>'request'") == 0,
      f"AI 항목 {n_ai}")
check("AI: 규칙 항목은 남기되 신뢰도 낮춤(≤0.35)",
      q("select count(*) from items where source='rule' and room_id=? and status='open' and confidence>0.35", rid) == 0,
      f"규칙 {before_rule}→{q('select count(*) from items where source=? and room_id=?', 'rule', rid)}")
res2 = extract_ai.run(c, client=fake)
check("AI: 새 메시지가 없으면 다시 보내지 않음", len(sent) == calls)
# 가림
m = extract_ai.mask("연락 010-1234-5678, 계좌 110-123-456789, 주민 900101-1234567, 카드 1234 5678 9012 3456, 금액 50,000원")
check("가림: 전화·계좌·주민·카드", all(x not in m for x in ["1234-5678", "456789", "1234567", "9012"]) and "50,000원" in m, m)
check("가림: 보낸 글에 원래 번호 없음", not any("010-" in s["messages"][0]["content"] and "[전화번호]" not in s["messages"][0]["content"]
                                       for s in sent))
# 한도
from talkbiseo import config  # noqa: E402
config.save({"ai_daily_limit": 0})
c.execute("update ai_rooms set last_rowid=0 where room_id=?", (rid,))
c.commit()
n0 = len(sent)
res3 = extract_ai.run(c, client=fake)
check("한도 0이면 호출 안 함", len(sent) == n0 and "한도" in res3.get("note", ""), res3.get("note", ""))
config.save({"ai_daily_limit": 50})
# 키 없으면 규칙만
real_get = extract_ai.get_key
extract_ai.get_key = lambda: ""
check("키 없으면 건너뜀", "키 없음" in extract_ai.run(c).get("skipped", ""))
extract_ai.get_key = real_get
# 수집 제외 방은 AI 못 켬
cl = web.app.test_client()
ex = c.execute("select id from rooms where status='collect' limit 1").fetchone()[0]
c.execute("update rooms set status='exclude' where id=?", (ex,))
c.commit()
cl.post(f"/rooms/{ex}/ai", data={"token": web.TOKEN, "on": "1"})
check("수집 제외 방은 AI 허락 불가", not q("select count(*) from ai_rooms where room_id=? and allowed=1", ex))
c.execute("update rooms set status='collect' where id=?", (ex,))
c.commit()

# 3) 화면
for path in ["/", "/todo", "/todo?show=done", "/todo?show=ignored", "/plans", "/plans?show=calendar", "/plans.ics",
             "/rooms", "/rooms?f=fail", "/calendar", "/settings", "/search?q=회의", "/send"]:
    r = cl.get(path)
    check(f"화면 {path}", r.status_code == 200, f"{len(r.data)}바이트")
it = c.execute("select id, due_date from items where kind='event' and due_date is not null limit 1").fetchone()
if it:
    cl.post(f"/items/{it[0]}/status", data={"token": web.TOKEN, "status": "calendar"})
    check("일정 → 달력에 넣기", q("select status from items where id=?", it[0]) == "calendar")
    r = cl.get("/calendar?ym=" + it[1][:7])
    check("달력에 표시", b"var(--y)" in r.data)
    ics = cl.get("/plans.ics").get_data(as_text=True)
    check(".ics 형식", ics.startswith("BEGIN:VCALENDAR") and "BEGIN:VEVENT" in ics)
t = c.execute("select id from items where kind='request' and status='open' limit 1").fetchone()[0]
cl.post(f"/items/{t}/status", data={"token": web.TOKEN, "status": "ignored"})
extract.run_rules(c, full=True)
check("무시한 건 다시 안 뜸", q("select status from items where id=?", t) == "ignored")
cl.post(f"/items/{t}/edit", data={"token": web.TOKEN, "text": "고친 내용", "due_date": "2026-12-30", "due_time": "9:00"})
check("수정(잘못된 시간은 비움)", tuple(c.execute("select text, due_date, due_time from items where id=?", (t,)).fetchone()) ==
      ("고친 내용", "2026-12-30", None))
cl.post("/items/add", data={"token": web.TOKEN, "kind": "promise", "text": "직접 넣은 약속", "due_date": "2026-12-29"})
check("직접 추가", q("select count(*) from items where source='manual'") == 1)
check("토큰 없으면 막힘", cl.post(f"/items/{t}/status", data={"status": "done"}).status_code == 403)

# 4) 같은 글 합치기 · 정렬 · 지난 항목(지어낸 항목)
import datetime as _dt  # noqa: E402
rooms3 = [r[0] for r in c.execute("select id from rooms limit 3")]
today = _dt.date.today()
fut, past = (today + _dt.timedelta(days=5)).isoformat(), (today - _dt.timedelta(days=5)).isoformat()
near = (today + _dt.timedelta(days=1)).isoformat()
ins = ("insert into items(key, kind, text, due_date, room_id, confidence, source, status, created, updated, msg_at) "
       "values(?,?,?,?,?,?,'rule','open',?,?,?)")
now = store.now()
for k, (txt, due, rm) in enumerate([("[시험] 송년회 회비 2만원 보내 주세요", fut, rooms3[0]),
                                    ("[시험] 송년회 회비 2만원 보내 주세요!!", fut, rooms3[1]),
                                    ("[시험] 송년회 회비 2만원 보내주세요", None, rooms3[2]),
                                    ("[시험] 내일 아침 서류 제출해 주세요", near, rooms3[0]),
                                    ("[시험] 지난주 마감 자료 주세요", past, rooms3[1])]):
    c.execute(ins, (f"test|{k}", "request", txt, due, rm, 0.9, now, now, now))
c.commit()
merged = extract.merge_similar(c)
keepers = c.execute("select id from items where text like '[시험] 송년회%' and status='open'").fetchall()
check("합치기: 같은 글 3개 → 1개", len(keepers) == 1 and merged >= 2, f"합친 수 {merged}")
check("합치기: 다른 방 2곳 표시", len(extract.merged_ids(c, keepers[0][0])) == 2)
check("합치기: 다른 글은 그대로", q("select count(*) from items where text like '[시험] 내일 아침%' and status='open'") == 1)
rows = web._items(c, "i.kind='request' and i.status='open' and i.text like '[시험]%'")
up, pst = web._split(rows)
check("정렬: 가까운 기한이 맨 위", up and up[0]["text"].startswith("[시험] 내일 아침"), "")
check("정렬: 지난 항목은 따로", [r["text"] for r in pst] == ["[시험] 지난주 마감 자료 주세요"])
check("정렬: 합친 항목에 다른 방 이름", any(len(r["others"]) == 2 for r in up))
html = cl.get("/todo").get_data(as_text=True)
check("화면: 기한 지난 항목 접기", "기한 지난 항목" in html and "<details>" in html)
check("화면: 같은 글 N곳 더", "곳 더:" in html)
c.execute("delete from items where id=?", (keepers[0][0],))
c.commit()
extract.merge_similar(c)
check("합치기: 남긴 항목이 지워지면 다시 살림", q("select count(*) from items where text like '[시험] 송년회%' and status='open'") >= 1)
c.execute("delete from items where text like '[시험]%'")
c.commit()
print(f"\n결과: {sum(results)}/{len(results)} 통과")
sys.exit(0 if all(results) else 1)
