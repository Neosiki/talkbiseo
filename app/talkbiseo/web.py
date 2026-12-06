# -*- coding: utf-8 -*-
"""내 PC(127.0.0.1)에서만 열리는 톡비서 화면."""
import calendar
import datetime as dt
import re
from urllib.parse import quote
import secrets
import sys
import threading
import time

from flask import Flask, abort, jsonify, redirect, render_template_string, request, url_for

from . import collector, config, scheduler, store

app = Flask(__name__)
TOKEN = secrets.token_urlsafe(16)  # 다른 웹사이트가 내 PC 화면에 몰래 요청하지 못하게
STATUS_KO = {"collect": "수집", "exclude": "제외", "quiet": "조용함"}

BASE = """<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>톡비서 · {{ title }}</title>
<style>
:root{color-scheme:light dark;--bg:light-dark(#fff,#1a1a19);--ink:light-dark(#111,#ecebe6);--mute:light-dark(#5b5b57,#a8a7a1);--con:light-dark(#d8d8d4,#2c2c2a);--con2:light-dark(#efefec,#232321);--line:light-dark(#c4c4bf,#3d3d3a);--y:#ffe600;--yi:#111}
*{box-sizing:border-box;min-width:0}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Hanken Grotesk","Noto Sans KR","Malgun Gothic",system-ui,sans-serif;word-break:keep-all}
.app{display:grid;grid-template-columns:200px minmax(0,1fr);min-height:100vh}
.side{border-right:1.5px solid var(--ink);padding:14px 10px;background:var(--con2);display:flex;flex-direction:column;gap:2px}
.side .logo{font-weight:700;font-size:18px;padding:4px 12px 14px}
.side a{color:var(--ink);text-decoration:none;padding:9px 12px;border-radius:6px;display:flex;justify-content:space-between}
.side a:hover{background:var(--con)}.side a.on{background:var(--ink);color:var(--bg)}.side a.soon{color:var(--mute)}
.side small{font-size:12px;opacity:.75}
main{padding:22px clamp(14px,3vw,36px);max-width:1100px}
h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:22px 0 8px}
.mute{color:var(--mute);font-size:13.5px}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:14px 0}
.kpi div{border:1px solid var(--line);padding:10px}.kpi b{display:block;font-size:24px;line-height:1.15}
table{border-collapse:collapse;width:100%;font-size:14px;margin:8px 0}
th,td{text-align:left;padding:8px;border-bottom:1px solid var(--line);vertical-align:top}th{border-bottom:1.5px solid var(--ink);font-size:13px}
.pill{display:inline-block;font-size:12px;padding:1px 8px;border-radius:999px;background:var(--con);white-space:nowrap}
.pill.warn{border:1px solid var(--ink);background:transparent}
.btn{all:unset;cursor:pointer;font-size:13px;border:1px solid var(--ink);padding:4px 11px;border-radius:5px;white-space:nowrap;display:inline-block}
.btn.y{background:var(--y);color:var(--yi);border-color:var(--yi)}.btn:focus-visible{outline:2px solid var(--ink)}
.btn[disabled]{opacity:.4;cursor:default}
form.inline{display:inline}details.inline{display:inline-block}details.inline[open]{display:block}select{border:1px solid var(--ink);padding:7px;font-size:15px;background:var(--bg);color:var(--ink);border-radius:5px}
input[type=text],input[type=number],input[type=search]{border:1px solid var(--ink);padding:7px 10px;font-size:15px;background:var(--bg);color:var(--ink);border-radius:5px}
.tabs a{margin-right:6px}.tabs a.on{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.cal{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:3px;margin-top:10px;font-size:13px}
.cal div,.cal a{border:1px solid var(--line);min-height:58px;padding:5px;color:var(--ink);text-decoration:none}
.cal .h{border:0;min-height:0;color:var(--mute);text-align:center}
.cal a:hover{background:var(--con2)}.cal .today{outline:2px solid var(--ink)}
.cal span{display:block;font-size:12px;font-weight:700}
.msg{padding:6px 0;border-bottom:1px solid var(--line)}.msg .who{font-weight:600}.msg .t{color:var(--mute);font-size:12.5px;margin-left:6px}
.msg pre{white-space:pre-wrap;font:inherit;margin:2px 0 0}
.msg:target{background:var(--y);color:var(--yi)}
mark{background:var(--y);color:var(--yi)}
.box{border:1px solid var(--line);padding:14px;margin:10px 0}
.soonbox{border:1.5px dashed var(--ink);padding:18px;margin-top:14px}
.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:8px 0}
label{display:block;margin:10px 0 4px;font-weight:600}
@media(max-width:700px){.app{grid-template-columns:1fr}.side{flex-direction:row;overflow-x:auto;border-right:0;border-bottom:1.5px solid var(--ink)}.side a{flex:none}.side .logo,.side small{display:none}}
</style></head><body><div class="app">
<nav class="side" aria-label="메뉴"><div class="logo">톡비서</div>
{% for href,label,badge,soon in menu %}<a href="{{ href }}" class="{{ 'on' if href==here else '' }} {{ 'soon' if soon else '' }}">{{ label }}{% if badge %}<small>{{ badge }}</small>{% endif %}</a>{% endfor %}
</nav><main>{{ body|safe }}</main></div>
<script>
// 수집 중이면 상태를 주기적으로 새로 고침
const st=document.getElementById('live');if(st){setInterval(async()=>{try{const r=await fetch('/status.json');const j=await r.json();st.textContent=j.running?('수집 중 · '+j.phase+' · '+j.message):('대기 · '+j.message)}catch(e){}},2000)}
</script></body></html>"""


_pool, _plock = [], threading.Lock()


class _Pooled:
    """암호화 DB는 여는 데 0.1초쯤 걸리므로(열쇠 계산) 연결을 재사용한다."""

    def __init__(self, c):
        self._c = c

    def __getattr__(self, k):
        return getattr(self._c, k)

    def close(self):
        with _plock:
            _pool.append(self._c)


def con():
    with _plock:
        c = _pool.pop() if _pool else None
    return _Pooled(c or store.connect())


def page(title, here, body_tpl, **kw):
    c = con()
    n_rooms = c.execute("select count(*) from rooms").fetchone()[0]
    try:
        n_todo = c.execute("select count(*) from items where kind in ('request','promise') and status='open'").fetchone()[0] or ""
        n_plan = c.execute("select count(*) from items where kind='event' and status='open'").fetchone()[0] or ""
    except Exception:
        n_todo = n_plan = ""
    c.close()
    n_todo, n_plan = str(n_todo), str(n_plan)
    try:
        c2 = con()
        n_send = str(c2.execute("select count(*) from outbox where status='received'").fetchone()[0] or "")
        c2.close()
    except Exception:
        n_send = ""
    menu = [("/", "오늘", "", False), ("/rooms", "대화방", str(n_rooms), False), ("/calendar", "달력", "", False),
            ("/search", "검색", "", False), ("/todo", "할 일", n_todo, False), ("/plans", "일정 후보", n_plan, False),
            ("/send", "보내기", n_send, False), ("/settings", "설정", "", False)]
    body = render_template_string(body_tpl, token=TOKEN, ko=STATUS_KO, **kw)
    return render_template_string(BASE, title=title, here=here, menu=menu, body=body)


def check_token():
    if request.form.get("token") != TOKEN:
        abort(403)


def _fmt(at):
    return (at or "")[:16].replace("T", " ")


app.jinja_env.filters["t"] = _fmt


def _hl(text, q):
    from markupsafe import Markup, escape
    if not q:
        return escape(text)
    parts = (text or "").split(q)
    return Markup(Markup("<mark>%s</mark>") % q).join(escape(p) for p in parts)


app.jinja_env.filters["hl"] = _hl


# ---------- 오늘 ----------
@app.route("/")
def today():
    c = con()
    cfg = config.load()
    q = lambda s, *a: c.execute(s, a).fetchone()[0]  # noqa: E731
    k = {
        "collect": q("select count(*) from rooms where status='collect'"),
        "exclude": q("select count(*) from rooms where status='exclude'"),
        "quiet": q("select count(*) from rooms where status='quiet'"),
        "fail": q("select count(*) from rooms where fail_count>0"),
        "msgs": q("select count(*) from messages"),
        "today": q("select count(*) from messages where substr(at,1,10)=?", dt.date.today().isoformat()),
        "rooms_today": q("select count(distinct room_id) from messages where substr(at,1,10)=?", dt.date.today().isoformat()),
    }
    runs = c.execute("select * from runs order by id desc limit 5").fetchall()
    last_end = c.execute("select max(ended) from runs where status in ('완료','중단')").fetchone()[0]
    since = (dt.datetime.now() - dt.timedelta(days=1)).isoformat(timespec="seconds")
    newc = {kd: q("select count(*) from items where kind=? and status='open' and created>=?", kd, since)
            for kd in ("request", "promise", "event")}
    top_todo = _split(_items(c, "i.kind in ('request','promise') and i.status='open' and (i.confidence>=0.5 or i.source='manual')"))[0][:5]
    top_plan = _split(_items(c, "i.kind='event' and i.status='open' and (i.confidence>=0.5 or i.source='manual') and i.due_date>=?",
                             dt.date.today().isoformat()))[0][:5]
    c.close()
    nxt = scheduler.next_slot(cfg)
    s = collector.STATE
    return page("오늘", "/", """
<h1>오늘, {{ d }}</h1>
<div class="mute">마지막 수집 {{ last_end|t if last_end else '없음' }} · 다음 예약 {{ nxt }} (PC를 {{ idle }}분 이상 안 쓸 때)</div>
<div class="row"><form method="post" action="/collect" class="inline"><input type="hidden" name="token" value="{{ token }}">
<button class="btn y" {{ 'disabled' if s.running else '' }}>지금 수집</button></form>
<form method="post" action="/pause" class="inline"><input type="hidden" name="token" value="{{ token }}">
<button class="btn">{{ '다시 시작' if s.paused else '일시정지' }}</button></form>
{% if s.running %}<form method="post" action="/stop" class="inline"><input type="hidden" name="token" value="{{ token }}"><button class="btn">멈춤</button></form>{% endif %}
<span class="mute" id="live">{{ ('수집 중 · '+s.phase) if s.running else ('일시정지' if s.paused else '대기') }}</span></div>
<div class="kpi"><div><b>{{ k.today }}</b>오늘 대화(메시지)</div><div><b>{{ k.rooms_today }}</b>오늘 대화한 방</div>
<div><b>{{ k.collect }}</b>수집하는 방</div><div><b>{{ k.quiet }}</b>조용한 방</div><div><b>{{ k.exclude }}</b>제외한 방</div><div><b>{{ k.fail }}</b>이름 맞춤 실패</div></div>
<h2>최근 수집</h2>
<table><thead><tr><th>시작</th><th>종류</th><th>방</th><th>새 메시지</th><th>결과</th></tr></thead><tbody>
{% for r in runs %}<tr><td>{{ r['started']|t }}</td><td>{{ r['trigger'] }}</td><td>{{ r['rooms_done'] }}/{{ r['planned'] }}{% if r['failed'] %} · 실패 {{ r['failed'] }}{% endif %}</td><td>{{ r['new_msgs'] }}</td><td>{{ r['status'] }} <span class="mute">{{ r['note'] or '' }}</span></td></tr>
{% else %}<tr><td colspan="5" class="mute">아직 수집 기록이 없습니다.</td></tr>{% endfor %}</tbody></table>
<h2>새로 뽑힌 할 일 · 일정 <span class="mute">최근 하루</span></h2>
<div class="kpi"><a href="/todo" class="box" style="margin:0;color:inherit;text-decoration:none"><b>{{ newc.request }}</b>요청받은 일</a>
<a href="/todo" class="box" style="margin:0;color:inherit;text-decoration:none"><b>{{ newc.promise }}</b>내가 약속한 일</a>
<a href="/plans" class="box" style="margin:0;color:inherit;text-decoration:none"><b>{{ newc.event }}</b>일정 후보</a></div>
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:18px">
<section><h2>할 일</h2>{% for i in top_todo %}<div class="msg"><span class="pill">{{ ko_kind[i['kind']] }}</span> {{ i['text'] }}
<span class="t">{{ ('기한 ' + i['due_date']) if i['due_date'] else '' }} · {{ i['room'] or '직접 추가' }}</span></div>{% else %}<p class="mute">남은 할 일이 없습니다.</p>{% endfor %}
<a class="btn" href="/todo">할 일 전체</a></section>
<section><h2>다가오는 일정 후보</h2>{% for i in top_plan %}<div class="msg"><b>{{ i['due_date'] or '날짜 미정' }} {{ i['due_time'] or '' }}</b> {{ i['text'] }}
<span class="t">{{ i['place'] or '' }} · {{ i['room'] or '직접 추가' }}</span></div>{% else %}<p class="mute">다가오는 일정 후보가 없습니다.</p>{% endfor %}
<a class="btn" href="/plans">일정 후보 전체</a></section></div>
""", d=dt.date.today().strftime("%m월 %d일"), runs=runs, last_end=last_end, nxt=nxt.strftime("%m/%d %H:%M") if nxt else "-",
        idle=cfg["idle_minutes"], s=s, k=k, newc=newc, top_todo=top_todo, top_plan=top_plan, ko_kind=KIND_KO)


@app.route("/collect", methods=["POST"])
def collect_now():
    check_token()
    if not collector.STATE.running:
        threading.Thread(target=collector.run, kwargs={"trigger": "지금 수집"}, daemon=True).start()
        time.sleep(0.3)
    return redirect(request.referrer or "/")


@app.route("/pause", methods=["POST"])
def pause():
    check_token()
    collector.STATE.paused = not collector.STATE.paused
    if collector.STATE.paused and collector.STATE.running:
        collector.request_stop("일시정지")
    return redirect(request.referrer or "/")


@app.route("/stop", methods=["POST"])
def stop():
    check_token()
    collector.request_stop("멈춤 버튼")
    return redirect(request.referrer or "/")


@app.route("/status.json")
def status():
    s = collector.STATE
    return jsonify(running=s.running, paused=s.paused, phase=s.phase, done=s.done, planned=s.planned, message=s.message)


# ---------- 대화방 ----------
@app.route("/rooms")
def rooms():
    f = request.args.get("f", "all")
    c = con()
    where = {"all": "1=1", "collect": "status='collect'", "exclude": "status='exclude'", "quiet": "status='quiet'",
             "fail": "fail_count>0", "manual": "source='manual'"}.get(f, "1=1")
    rows = c.execute(f"select r.*, coalesce(a.allowed,0) ai from rooms r left join ai_rooms a on a.room_id=r.id "
                     f"where {where.replace('status', 'r.status').replace('fail_count', 'r.fail_count').replace('source', 'r.source')} "
                     f"order by (r.my_last_at is null), r.my_last_at desc, "
                     f"(r.last_msg_at is null), r.last_msg_at desc, r.list_order").fetchall()
    cnt = {k: c.execute(f"select count(*) from rooms where {w}").fetchone()[0] for k, w in
           [("collect", "status='collect'"), ("exclude", "status='exclude'"), ("quiet", "status='quiet'"), ("fail", "fail_count>0")]}
    c.close()
    return page("대화방", "/rooms", """
<h1>대화방 관리</h1><div class="mute">수집 {{ cnt.collect }} · 제외 {{ cnt.exclude }} · 조용한 방 {{ cnt.quiet }} · 이름 맞춤 실패 {{ cnt.fail }}</div>
<div class="row tabs">{% for k,l in [('all','전체'),('collect','수집'),('exclude','제외'),('quiet','조용함'),('fail','실패'),('manual','직접 등록')] %}<a class="btn {{ 'on' if f==k else '' }}" href="?f={{ k }}">{{ l }}</a>{% endfor %}</div>
<form method="post" action="/rooms/add" class="row"><input type="hidden" name="token" value="{{ token }}">
<input type="text" name="name" placeholder="방 이름(카톡 창 제목과 똑같이)" aria-label="직접 등록할 방 이름" required style="width:min(100%,340px)"><button class="btn y">직접 등록</button></form>
<div class="mute">‘AI 허락’을 켠 방만 Claude로 할 일·일정을 더 정확히 뽑습니다(기본은 꺼짐, 그 밖의 방은 PC 안에서 규칙으로만). 설정에 API 키가 있어야 합니다.</div>
<table><thead><tr><th>방</th><th>마지막 대화</th><th>내 마지막 글</th><th>메시지</th><th>상태</th><th>AI 분석</th></tr></thead><tbody>
{% for r in rows %}<tr><td><a href="/room/{{ r['id'] }}">{{ r['name'] }}</a>
{% if r['source']=='manual' %} <span class="pill">직접 등록</span>{% endif %}
{% if not r['verified'] %} <span class="pill">이름 미확인</span>{% endif %}
{% if r['fail_count'] %} <span class="pill warn">이름 맞춤 실패 {{ r['fail_count'] }}회 · {{ r['fail_kind'] }}</span>
<form method="post" action="/rooms/{{ r['id'] }}/rename" class="row" style="margin-top:6px"><input type="hidden" name="token" value="{{ token }}">
<input type="text" name="name" value="{{ r['name'] }}" aria-label="이 방의 실제 이름 직접 넣기" title="카톡 채팅방 창 제목과 똑같이 넣어 주세요" required style="width:min(100%,300px)"><button class="btn y">직접 이름 넣기</button></form>{% endif %}</td>
<td>{{ r['last_msg_at']|t or (r['list_when'] or '-') }}</td><td>{{ r['my_last_at']|t or '-' }}</td><td>{{ r['msg_count'] }}</td>
<td><form method="post" action="/rooms/{{ r['id'] }}/status" class="inline"><input type="hidden" name="token" value="{{ token }}">
{% for st in ['collect','exclude','quiet'] %}<button class="btn {{ 'y' if r['status']==st else '' }}" name="status" value="{{ st }}" aria-pressed="{{ 'true' if r['status']==st else 'false' }}">{{ ko[st] }}</button> {% endfor %}
{% if r['source']=='manual' %}<button class="btn" formaction="/rooms/{{ r['id'] }}/remove">삭제</button>{% endif %}</form></td>
<td><form method="post" action="/rooms/{{ r['id'] }}/ai" class="inline"><input type="hidden" name="token" value="{{ token }}">
<input type="hidden" name="on" value="{{ '0' if r['ai'] else '1' }}">
<button class="btn {{ 'y' if r['ai'] else '' }}" aria-pressed="{{ 'true' if r['ai'] else 'false' }}" {{ 'disabled title="수집 제외 방은 켤 수 없습니다"' if r['status']=='exclude' and not r['ai'] else '' }}>{{ 'AI 허락함' if r['ai'] else 'AI 꺼짐' }}</button></form></td></tr>
{% else %}<tr><td colspan="6" class="mute">방이 없습니다. ‘지금 수집’을 누르면 카톡 방 목록을 읽어 옵니다.</td></tr>{% endfor %}</tbody></table>
""", rows=rows, cnt=cnt, f=f)


@app.route("/rooms/add", methods=["POST"])
def rooms_add():
    check_token()
    name = (request.form.get("name") or "").strip()
    if name:
        c = con()
        store.add_manual(c, name)
        c.commit()
        c.close()
        collector.write_manual(collector.manual_names() + [name])
    return redirect("/rooms?f=manual")


@app.route("/rooms/<int:rid>/remove", methods=["POST"])
def rooms_remove(rid):
    check_token()
    c = con()
    r = c.execute("select name, source from rooms where id=?", (rid,)).fetchone()
    if r and r["source"] == "manual":
        c.execute("delete from rooms where id=?", (rid,))
        c.commit()
        collector.write_manual([n for n in collector.manual_names() if n != r["name"]])
    c.close()
    return redirect(request.referrer or "/rooms")


@app.route("/rooms/<int:rid>/rename", methods=["POST"])
def rooms_rename(rid):
    """이름 맞춤에 실패한 방에 사용자가 실제 이름(카톡 창 제목)을 직접 넣는다. 같은 이름의 방이 있으면 합친다."""
    check_token()
    name = (request.form.get("name") or "").strip()
    if name:
        c = con()
        if c.execute("select 1 from rooms where id=?", (rid,)).fetchone():
            rid = store.set_verified_name(c, rid, name)
            c.execute("update rooms set fail_count=0, fail_kind=null, status=case when status='exclude' then status "
                      "else 'collect' end, updated=? where id=?", (store.now(), rid))
            c.commit()
        c.close()
    return redirect(request.referrer or "/rooms?f=fail")


@app.route("/rooms/<int:rid>/status", methods=["POST"])
def rooms_status(rid):
    check_token()
    st = request.form.get("status")
    if st in STATUS_KO:
        c = con()
        c.execute("update rooms set status=?, fail_count=0, updated=? where id=?", (st, store.now(), rid))
        c.commit()
        c.close()
    return redirect(request.referrer or "/rooms")


# ---------- 방 대화 ----------
@app.route("/room/<int:rid>")
def room(rid):
    d = request.args.get("date")
    c = con()
    r = c.execute("select * from rooms where id=?", (rid,)).fetchone()
    if not r:
        abort(404)
    if d:
        msgs = c.execute("select rowid rid, * from messages where room_id=? and substr(at,1,10)=? order by at, rowid", (rid, d)).fetchall()
    else:
        msgs = c.execute("select * from (select rowid rid, * from messages where room_id=? order by at desc, rowid desc limit 300) "
                         "order by at, rid", (rid,)).fetchall()
    days = c.execute("select substr(at,1,10) d, count(*) n from messages where room_id=? group by d order by d desc limit 60", (rid,)).fetchall()
    c.close()
    return page(r["name"], "/rooms", """
<h1>{{ r['name'] }}</h1><div class="mute">{{ ko[r['status']] }} · 메시지 {{ r['msg_count'] }} · 마지막 대화 {{ r['last_msg_at']|t or '-' }} · 내 마지막 글 {{ r['my_last_at']|t or '-' }}</div>
<div class="row">{% for x in days %}<a class="btn {{ 'y' if x['d']==d else '' }}" href="?date={{ x['d'] }}">{{ x['d'][5:] }} <small>{{ x['n'] }}</small></a>{% endfor %}<a class="btn" href="?">최근</a></div>
{% for m in msgs %}<div class="msg" id="m{{ m['rid'] }}"><span class="who">{{ m['sender'] }}</span><span class="t">{{ m['at']|t }}</span><pre>{{ m['text'] }}</pre></div>
{% else %}<p class="mute">저장된 대화가 없습니다.</p>{% endfor %}
""", r=r, msgs=msgs, days=days, d=d)


# ---------- 달력 ----------
@app.route("/calendar")
def cal():
    ym = request.args.get("ym") or dt.date.today().strftime("%Y-%m")
    y, m = map(int, ym.split("-"))
    first = dt.date(y, m, 1)
    days = calendar.monthrange(y, m)[1]
    c = con()
    cnt = dict(c.execute("select substr(at,1,10) d, count(distinct room_id) from messages where substr(at,1,7)=? group by d", (ym,)).fetchall())
    evs = {}
    for e in c.execute("select due_date, due_time, text from items where kind='event' and status='calendar' and substr(due_date,1,7)=? "
                       "order by due_time", (ym,)).fetchall():
        evs.setdefault(e["due_date"], []).append(e)
    c.close()
    prev = (first - dt.timedelta(days=1)).strftime("%Y-%m")
    nxt = (first + dt.timedelta(days=days)).strftime("%Y-%m")
    lead = (first.weekday() + 1) % 7  # 일요일 시작
    cells = [None] * lead + [first + dt.timedelta(days=i) for i in range(days)]
    return page("달력", "/calendar", """
<h1>{{ y }}년 {{ m }}월</h1><div class="mute">숫자는 그날 대화가 오간 방 수 · 날짜를 누르면 그날 방과 대화</div>
<div class="row"><a class="btn" href="?ym={{ prev }}">‹ 이전 달</a><a class="btn" href="?">이번 달</a><a class="btn" href="?ym={{ nxt }}">다음 달 ›</a></div>
<div class="cal">{% for w in ['일','월','화','수','목','금','토'] %}<div class="h">{{ w }}</div>{% endfor %}
{% for d in cells %}{% if d %}{% set n = cnt.get(d.isoformat()) %}<a href="/day/{{ d.isoformat() }}" class="{{ 'today' if d==today else '' }}">{{ d.day }}{% if n %}<span>{{ n }}곳</span>{% endif %}{% for e in evs.get(d.isoformat(), [])[:2] %}<em class="pill" style="display:block;font-style:normal;background:var(--y);color:var(--yi);overflow:hidden;text-overflow:ellipsis">{{ e['due_time'] or '' }} {{ e['text'] }}</em>{% endfor %}</a>{% else %}<div></div>{% endif %}{% endfor %}</div>
<div class="mute">노란 칸은 ‘일정 후보’에서 달력에 넣은 일정입니다.</div>
""", y=y, m=m, prev=prev, nxt=nxt, cells=cells, cnt=cnt, today=dt.date.today(), evs=evs)


@app.route("/day/<d>")
def day(d):
    try:
        dt.date.fromisoformat(d)
    except ValueError:
        abort(404)
    c = con()
    rooms_ = c.execute("select r.id, r.name, count(*) n, min(m.at) a, max(m.at) b from messages m join rooms r on r.id=m.room_id "
                       "where substr(m.at,1,10)=? group by r.id order by b desc", (d,)).fetchall()
    evs = c.execute("select * from items where kind='event' and status='calendar' and due_date=? order by due_time", (d,)).fetchall()
    msgs = {}
    for r in rooms_:
        msgs[r["id"]] = c.execute("select rowid rid, * from messages where room_id=? and substr(at,1,10)=? order by at, rowid limit 30", (r["id"], d)).fetchall()
    c.close()
    return page(d, "/calendar", """
<h1>{{ d }}</h1><div class="mute">대화가 오간 방 {{ rooms|length }}곳</div>
{% if evs %}<h2>이날 일정</h2>{% for e in evs %}<div class="msg"><b>{{ e['due_time'] or '종일' }}</b> {{ e['text'] }} <span class="t">{{ e['place'] or '' }}</span></div>{% endfor %}<h2>대화</h2>{% endif %}
{% for r in rooms %}<details class="box"><summary><b>{{ r['name'] }}</b> <span class="mute">· {{ r['n'] }}개 · {{ r['a'][11:16] }}~{{ r['b'][11:16] }}</span></summary>
{% for m in msgs[r['id']] %}<div class="msg"><span class="who">{{ m['sender'] }}</span><span class="t">{{ m['at'][11:16] }}</span><pre>{{ m['text'] }}</pre></div>{% endfor %}
<a class="btn" href="/room/{{ r['id'] }}?date={{ d }}">이 방 그날 대화 전체</a></details>
{% else %}<p class="mute">이날 저장된 대화가 없습니다.</p>{% endfor %}
""", d=d, rooms=rooms_, msgs=msgs, evs=evs)


# ---------- 검색 ----------
@app.route("/search")
def search():
    q = request.args.get("q", "")
    t0 = time.perf_counter()
    c = con()
    res = store.search(c, q) if q else []
    c.close()
    ms = (time.perf_counter() - t0) * 1000
    nrooms = len({r["room_id"] for r in res})
    return page("검색", "/search", """
<h1>통합 검색</h1>
<form class="row" role="search"><input type="search" name="q" value="{{ q }}" placeholder="예: 견적서, 계좌" aria-label="검색어" style="width:min(100%,420px)" autofocus><button class="btn y">검색</button></form>
{% if q %}<div class="mute">결과 {{ res|length }}건 · {{ nrooms }}개 방 · {{ '%.0f'|format(ms) }}ms{% if q|length < 3 %} · 두 글자 이하는 느린 방식으로 찾습니다{% endif %}</div>{% endif %}
{% for m in res %}<div class="msg"><a href="/room/{{ m['room_id'] }}?date={{ m['at'][:10] }}#m{{ m['rid'] }}"><b>{{ m['room'] }}</b></a> <span class="t">{{ m['at']|t }} · {{ m['sender'] }}</span>
<pre>{{ m['text'] | hl(q) }}</pre></div>{% endfor %}
""", q=q, res=res, ms=ms, nrooms=nrooms)


# ---------- 할 일 · 일정 후보 ----------
KIND_KO = {"request": "요청받은 일", "promise": "내가 약속한 일", "event": "일정 후보"}
ITEM_SQL = ("select i.*, r.name room from items i left join rooms r on r.id=i.room_id where {w} "
            "order by (i.due_date is null), i.due_date, i.due_time, i.msg_at desc limit 300")

ITEM_ROW = """{% macro item(i, plan=False) %}<div class="box" id="it{{ i['id'] }}">
<div><b>{{ i['text'] }}</b></div>
<div class="mute">{% if i['due_date'] %}<span class="pill warn">{{ '기한 ' if not plan else '' }}{{ i['due_date'] }}{{ ' ' + i['due_time'] if i['due_time'] else '' }}</span> {% endif %}
{% if i['place'] %}<span class="pill">{{ i['place'] }}</span> {% endif %}
{% if i['room_id'] %}<a href="/room/{{ i['room_id'] }}?date={{ (i['msg_at'] or '')[:10] }}#m{{ i['msg_rowid'] }}">{{ i['room'] or '방' }}</a> · {{ i['sender'] or '' }} · {{ i['msg_at']|t }}{% else %}직접 추가{% endif %}
 · {{ {'rule':'규칙','ai':'Claude','manual':'직접'}.get(i['source'], i['source']) }} {{ '%d'|format((i['confidence'] or 0)*100) }}%
{% if i['others'] %}<br>같은 글 {{ i['others']|length }}곳 더: {{ i['others']|join(', ') }}{% endif %}</div>
<div class="row"><form method="post" action="/items/{{ i['id'] }}/status" class="inline"><input type="hidden" name="token" value="{{ token }}">
{% if plan %}<button class="btn y" name="status" value="calendar">달력에 넣기</button>{% else %}<button class="btn y" name="status" value="done">완료</button>{% endif %}
<button class="btn" name="status" value="ignored">무시</button></form>
<details class="inline"><summary class="btn">수정</summary>
<form method="post" action="/items/{{ i['id'] }}/edit" class="row"><input type="hidden" name="token" value="{{ token }}">
<input type="text" name="text" value="{{ i['text'] }}" aria-label="내용" style="width:min(100%,360px)">
<input type="text" name="due_date" value="{{ i['due_date'] or '' }}" placeholder="YYYY-MM-DD" aria-label="날짜" style="width:130px">
<input type="text" name="due_time" value="{{ i['due_time'] or '' }}" placeholder="HH:MM" aria-label="시간" style="width:90px">
{% if plan %}<input type="text" name="place" value="{{ i['place'] or '' }}" placeholder="장소" aria-label="장소" style="width:150px">{% endif %}
<button class="btn y">저장</button></form></details></div></div>{% endmacro %}"""

ADD_FORM = """<details class="box"><summary><b>직접 추가</b></summary>
<form method="post" action="/items/add" class="row"><input type="hidden" name="token" value="{{ token }}">
<select name="kind" aria-label="종류">{% for k in kinds %}<option value="{{ k }}">{{ ko_kind[k] }}</option>{% endfor %}</select>
<input type="text" name="text" placeholder="내용" aria-label="내용" required style="width:min(100%,320px)">
<input type="text" name="due_date" placeholder="YYYY-MM-DD" aria-label="날짜" style="width:130px">
<input type="text" name="due_time" placeholder="HH:MM" aria-label="시간" style="width:90px">
<input type="text" name="place" placeholder="장소(일정)" aria-label="장소" style="width:140px"><button class="btn y">추가</button></form></details>"""

EXTRACT_BTN = """<form method="post" action="/extract" class="inline"><input type="hidden" name="token" value="{{ token }}">
<button class="btn y">지금 정리</button></form> <span class="mute">마지막 정리 {{ ext_at|t or '없음' }} · 수집이 끝날 때마다 자동으로 정리합니다</span>"""


def _items(c, where, *args):
    """항목 목록(dict). 합친 항목이 있으면 'others'에 다른 방 이름들."""
    from . import extract
    out = []
    for r in c.execute(ITEM_SQL.format(w=where), args).fetchall():
        d = dict(r)
        ids = extract.merged_ids(c, d["id"])
        d["others"] = [x[0] or "방" for x in c.execute(
            "select r.name from items i left join rooms r on r.id=i.room_id where i.id in (%s)" % ",".join("?" * len(ids)), ids
        ).fetchall()] if ids else []
        out.append(d)
    return out


def _split(rows):
    """(다가오는 것: 날짜 가까운 순 → 날짜 없는 것: 최근 순, 지난 것: 최근 순)."""
    today = dt.date.today().isoformat()
    up = sorted([r for r in rows if r["due_date"] and r["due_date"] >= today], key=lambda r: (r["due_date"], r["due_time"] or "99"))
    nodate = sorted([r for r in rows if not r["due_date"]], key=lambda r: r["msg_at"] or "", reverse=True)
    past = sorted([r for r in rows if r["due_date"] and r["due_date"] < today], key=lambda r: (r["due_date"], r["due_time"] or ""), reverse=True)
    return up + nodate, past


@app.route("/todo")
def todo():
    show = request.args.get("show", "open")
    c = con()
    st = {"open": "i.status='open'", "done": "i.status='done'", "ignored": "i.status='ignored'"}.get(show, "i.status='open'")
    low = request.args.get("all") == "1"
    cf = "" if low or show != "open" else " and (i.confidence>=0.5 or i.source='manual')"
    req, req_past = _split(_items(c, f"i.kind='request' and {st}{cf}"))
    pro, pro_past = _split(_items(c, f"i.kind='promise' and {st}{cf}"))
    hidden = 0 if low else c.execute("select count(*) from items where kind in ('request','promise') and status='open' and confidence<0.5 and source<>'manual'").fetchone()[0]
    ext_at = store.meta_get(c, "extract_at", "")
    c.close()
    return page("할 일", "/todo", ITEM_ROW + """
<h1>할 일</h1><div class="row">""" + EXTRACT_BTN + """</div>
<div class="row tabs">{% for k,l in [('open','남은 일'),('done','완료'),('ignored','무시')] %}<a class="btn {{ 'on' if show==k else '' }}" href="?show={{ k }}">{{ l }}</a>{% endfor %}</div>
""" + ADD_FORM + """
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:18px">
<section><h2>요청받은 일 <span class="mute">{{ req|length }}</span></h2>{% for i in req %}{{ item(i) }}{% else %}<p class="mute">없습니다.</p>{% endfor %}
{% if req_past %}<details><summary class="btn">기한 지난 항목 {{ req_past|length }}</summary>{% for i in req_past %}{{ item(i) }}{% endfor %}</details>{% endif %}</section>
<section><h2>내가 약속한 일 <span class="mute">{{ pro|length }}</span></h2>{% for i in pro %}{{ item(i) }}{% else %}<p class="mute">없습니다.</p>{% endfor %}
{% if pro_past %}<details><summary class="btn">기한 지난 항목 {{ pro_past|length }}</summary>{% for i in pro_past %}{{ item(i) }}{% endfor %}</details>{% endif %}</section></div>
{% if hidden %}<div class="mute">확실하지 않은 후보 {{ hidden }}개는 숨겼습니다. <a href="?show=open&all=1">모두 보기</a></div>{% endif %}
""", req=req, pro=pro, req_past=req_past, pro_past=pro_past, show=show, ext_at=ext_at, hidden=hidden, kinds=["request", "promise", "event"], ko_kind=KIND_KO)


@app.route("/plans")
def plans():
    show = request.args.get("show", "open")
    c = con()
    st = {"open": "i.status='open'", "calendar": "i.status='calendar'", "ignored": "i.status='ignored'"}.get(show, "i.status='open'")
    low = request.args.get("all") == "1"
    cf = "" if low or show != "open" else " and (i.confidence>=0.5 or i.source='manual')"
    ev, ev_past = _split(_items(c, f"i.kind='event' and {st}{cf}"))
    hidden = 0 if low else c.execute("select count(*) from items where kind='event' and status='open' and confidence<0.5 and source<>'manual'").fetchone()[0]
    ext_at = store.meta_get(c, "extract_at", "")
    c.close()
    return page("일정 후보", "/plans", ITEM_ROW + """
<h1>일정 후보</h1><div class="row">""" + EXTRACT_BTN + """ <a class="btn" href="/plans.ics">.ics로 내보내기</a></div>
<div class="row tabs">{% for k,l in [('open','후보'),('calendar','달력에 넣음'),('ignored','무시')] %}<a class="btn {{ 'on' if show==k else '' }}" href="?show={{ k }}">{{ l }}</a>{% endfor %}</div>
{% if hidden %}<div class="mute">확실하지 않은 후보 {{ hidden }}개는 숨겼습니다. <a href="?show=open&all=1">모두 보기</a></div>{% endif %}
""" + ADD_FORM + """
{% for i in ev %}{{ item(i, True) }}{% else %}<p class="mute">없습니다.</p>{% endfor %}
{% if ev_past %}<details><summary class="btn">지난 일정 {{ ev_past|length }}</summary>{% for i in ev_past %}{{ item(i, True) }}{% endfor %}</details>{% endif %}
""", ev=ev, ev_past=ev_past, show=show, ext_at=ext_at, hidden=hidden, kinds=["event", "request", "promise"], ko_kind=KIND_KO)


def _ics_text(rows):
    def esc(s):
        return (s or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//TalkBiseo//KO", "CALSCALE:GREGORIAN"]
    stamp = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
    for r in rows:
        if not r["due_date"]:
            continue
        d = r["due_date"].replace("-", "")
        out += ["BEGIN:VEVENT", f"UID:talkbiseo-{r['id']}@local", f"DTSTAMP:{stamp}"]
        if r["due_time"]:
            s = dt.datetime.fromisoformat(f"{r['due_date']}T{r['due_time']}")
            out += [f"DTSTART:{s.strftime('%Y%m%dT%H%M%S')}", f"DTEND:{(s + dt.timedelta(hours=1)).strftime('%Y%m%dT%H%M%S')}"]
        else:
            e = (dt.date.fromisoformat(r["due_date"]) + dt.timedelta(days=1)).strftime("%Y%m%d")
            out += [f"DTSTART;VALUE=DATE:{d}", f"DTEND;VALUE=DATE:{e}"]
        out += [f"SUMMARY:{esc(r['text'])}"] + ([f"LOCATION:{esc(r['place'])}"] if r["place"] else []) + ["END:VEVENT"]
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


@app.route("/plans.ics")
def plans_ics():
    """달력에 넣은 일정(없으면 남은 후보 전부)을 .ics 파일로."""
    c = con()
    rows = c.execute("select * from items where kind='event' and status='calendar' and due_date is not null").fetchall()
    if not rows:
        rows = c.execute("select * from items where kind='event' and status='open' and due_date is not null").fetchall()
    c.close()
    from flask import Response
    return Response(_ics_text(rows), mimetype="text/calendar",
                    headers={"Content-Disposition": "attachment; filename=talkbiseo.ics"})


def _clean_due(form):
    d, t = (form.get("due_date") or "").strip(), (form.get("due_time") or "").strip()
    try:
        d = dt.date.fromisoformat(d).isoformat() if d else None
    except ValueError:
        d = None
    t = t if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t or "") else None
    return d, t


@app.route("/items/<int:iid>/status", methods=["POST"])
def item_status(iid):
    check_token()
    st = request.form.get("status")
    if st in ("open", "done", "ignored", "calendar"):
        c = con()
        c.execute("update items set status=?, updated=? where id=?", (st, store.now(), iid))
        c.commit()
        c.close()
    return redirect(request.referrer or "/todo")


@app.route("/items/<int:iid>/edit", methods=["POST"])
def item_edit(iid):
    check_token()
    text = (request.form.get("text") or "").strip()
    d, t = _clean_due(request.form)
    if text:
        c = con()
        c.execute("update items set text=?, due_date=?, due_time=?, place=coalesce(?, place), updated=? where id=?",
                  (text[:300], d, t, request.form.get("place"), store.now(), iid))
        c.commit()
        c.close()
    return redirect(request.referrer or "/todo")


@app.route("/items/add", methods=["POST"])
def item_add():
    check_token()
    kind = request.form.get("kind")
    text = (request.form.get("text") or "").strip()
    d, t = _clean_due(request.form)
    if kind in KIND_KO and text:
        c = con()
        c.execute("insert into items(key, kind, text, due_date, due_time, place, confidence, source, status, created, updated) "
                  "values(?,?,?,?,?,?,1.0,'manual','open',?,?)",
                  (f"manual|{secrets.token_hex(6)}", kind, text[:300], d, t, (request.form.get("place") or "").strip(),
                   store.now(), store.now()))
        c.commit()
        c.close()
    return redirect(request.referrer or ("/plans" if kind == "event" else "/todo"))


@app.route("/extract", methods=["POST"])
def extract_now():
    check_token()
    from . import extract
    threading.Thread(target=extract.run_all, kwargs={"trigger": "지금 정리"}, daemon=True).start()
    time.sleep(1.5)
    return redirect(request.referrer or "/todo")


@app.route("/rooms/<int:rid>/ai", methods=["POST"])
def rooms_ai(rid):
    """방마다 Claude 분석 허락. 수집 제외 방은 켤 수 없다."""
    check_token()
    on = request.form.get("on") == "1"
    c = con()
    r = c.execute("select status from rooms where id=?", (rid,)).fetchone()
    if r and not (on and r["status"] == "exclude"):
        # 처음 켤 때는 최근 7일 대화부터 분석(오래된 대화를 한꺼번에 보내지 않음)
        week = (dt.date.today() - dt.timedelta(days=7)).isoformat()
        last = c.execute("select coalesce(max(rowid),0) from messages where room_id=? and at<?", (rid, week)).fetchone()[0]
        c.execute("insert into ai_rooms(room_id, allowed, last_rowid) values(?,?,?) on conflict(room_id) do update "
                  "set allowed=excluded.allowed", (rid, 1 if on else 0, last))
        c.commit()
    c.close()
    return redirect(request.referrer or "/rooms")


SEND_KO = {"received": "받음", "drafting": "넣는 중", "drafted": "초안 넣음", "cancelled": "취소", "failed": "실패"}


@app.route("/send")
def send_page():
    from . import sync
    c = con()
    wait = c.execute("select * from outbox where status in ('received','drafting') order by created").fetchall()
    done = c.execute("select * from outbox where status not in ('received','drafting') order by updated desc limit 30").fetchall()
    pull_at, err = store.meta_get(c, "pull_at", ""), store.meta_get(c, "sync_error", "")
    c.close()
    msg = request.args.get("m", "")
    ask = request.args.get("ask", "")
    if ask and not any(o["id"] == ask and o["status"] == "received" for o in wait):
        ask = ""
    return page("보내기", "/send", """<h1>보내기</h1>
<div class="mute">휴대폰에서 고른 방과 글이 여기에 옵니다. <b>[카톡에 초안 띄우기]</b>를 누르면 그 방을 열어 비어 있는 입력창에 글만 넣습니다.
보내기(엔터)는 톡비서가 하지 않습니다. 확인한 뒤 직접 엔터를 눌러 주세요.</div>
<div class="row"><form method="post" action="/send/pull" class="inline"><input type="hidden" name="token" value="{{ token }}">
<button class="btn">대기열 지금 확인</button></form>
<span class="mute">{{ '동기화 꺼짐(설정에서 켜기)' if not on else ('마지막 확인 ' + (pull_at|t or '없음') + ' · 30초마다 자동') }}</span></div>
{% if err %}<div class="mute">최근 오류: {{ err }}</div>{% endif %}
{% if msg %}<div class="box" role="status"><b>{{ msg }}</b></div>{% endif %}
{% if ask %}<div class="box" role="alert"><b>클립보드에 되돌릴 수 없는 내용(그림 파일 형식 등)이 있어요.</b>
<div class="mute">초안을 넣는 동안 클립보드를 잠깐 빌려 쓰는데, 지금 복사해 둔 것 중 일부는 원래대로 돌아오지 않을 수 있어요. 필요하면 먼저 붙여넣어 두세요.</div>
<div class="row"><form method="post" action="/send/{{ ask }}/draft" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="force" value="1">
<button class="btn y">그래도 초안 띄우기</button></form><a class="btn" href="/send">그만두기</a></div></div>{% endif %}
<h2>보낼 글 <span class="mute">{{ wait|length }}</span></h2>
{% for o in wait %}<div class="box"><div><span class="pill">{{ o['room'] }}</span> <span class="mute">{{ o['created']|t }}</span></div>
<div style="white-space:pre-wrap;margin:8px 0">{{ o['text'] }}</div>
<div class="row"><form method="post" action="/send/{{ o['id'] }}/draft" class="inline"><input type="hidden" name="token" value="{{ token }}">
<button class="btn y" {{ 'disabled' if o['status']!='received' else '' }}>카톡에 초안 띄우기</button></form>
<form method="post" action="/send/{{ o['id'] }}/cancel" class="inline"><input type="hidden" name="token" value="{{ token }}"><button class="btn">취소</button></form></div></div>
{% else %}<p class="mute">기다리는 글이 없습니다.</p>{% endfor %}
<h2>지난 기록</h2><table><thead><tr><th>받은 때</th><th>방</th><th>상태</th><th>메모</th></tr></thead><tbody>
{% for o in done %}<tr><td>{{ o['created']|t }}</td><td>{{ o['room'] or '-' }}</td><td>{{ ko_st.get(o['status'], o['status']) }}</td><td class="mute">{{ o['note'] or '' }}</td></tr>
{% else %}<tr><td colspan="4" class="mute">없습니다.</td></tr>{% endfor %}</tbody></table>
<script>setTimeout(function(){ if(!document.querySelector('form:focus-within')) location.replace('/send'); }, 30000);</script>
""", wait=wait, done=done, pull_at=pull_at, err=err, msg=msg, ask=ask, on=sync.enabled(), ko_st=SEND_KO)


@app.route("/send/pull", methods=["POST"])
def send_pull():
    check_token()
    from . import sync
    try:
        n = sync.pull()
        m = f"새 글 {n}개를 받았습니다."
    except Exception as e:
        m = f"확인 실패: {e}"
    return redirect("/send?m=" + quote(m))


@app.route("/send/<oid>/draft", methods=["POST"])
def send_draft(oid):
    check_token()
    from . import sync
    if request.form.get("force") != "1":
        from . import pocbase
        if pocbase.clip_unrestorable():
            return redirect("/send?ask=" + quote(oid))
    ok, m = sync.draft(oid)
    return redirect("/send?m=" + quote(("완료: " if ok else "못 함: ") + m))


@app.route("/send/<oid>/cancel", methods=["POST"])
def send_cancel(oid):
    check_token()
    from . import sync
    sync.cancel(oid)
    return redirect("/send?m=" + quote("취소했습니다."))


# ---------- 설정 ----------
@app.route("/settings", methods=["GET", "POST"])
def settings():
    shown = ""
    if request.method == "POST":
        check_token()
        act = request.form.get("act")
        if act == "save":
            times = [t.strip() for t in request.form.get("schedule", "").split(",") if t.strip()]
            new = {"my_name": request.form.get("my_name", "").strip(), "schedule": times}
            for k in ("idle_minutes", "max_rooms", "recent_days", "quiet_days"):
                try:
                    new[k] = max(1, int(request.form.get(k)))
                except (TypeError, ValueError):
                    pass
            new["max_rooms"] = min(new.get("max_rooms", 300), 300)
            config.save(new)
            c = con()
            me = new["my_name"] or store.meta_get(c, "my_name_auto", "")
            for (x,) in c.execute("select id from rooms").fetchall():
                store.refresh_room_stats(c, x, me)
            c.commit()
            c.close()
        elif act == "autostart":
            on = request.form.get("on") == "1"
            set_autostart(on)
            config.save({"autostart": on})
        elif act == "recovery":
            shown = store.recovery_code()
        elif act == "restore":
            shown = "열쇠를 되살렸습니다." if store.restore_key(request.form.get("code")) else "그 코드로는 저장소가 열리지 않습니다."
        elif act == "ai_key":
            from . import extract_ai
            k = (request.form.get("key") or "").strip()
            if k:
                extract_ai.set_key(k)
                shown = "API 키를 저장했습니다(윈도우 자격 증명 관리자)."
        elif act == "ai_key_del":
            from . import extract_ai
            extract_ai.delete_key()
            shown = "API 키를 지웠습니다. 이제 규칙으로만 정리합니다."
        elif act == "ai_test":
            from . import extract_ai
            ok, msg = extract_ai.test_connection()
            shown = ("연결 시험 성공: " if ok else "연결 시험 실패: ") + msg
        elif act == "ai_limit":
            try:
                config.save({"ai_daily_limit": max(0, min(1000, int(request.form.get("limit"))))})
            except (TypeError, ValueError):
                pass
        elif act == "sb_keys":
            from . import sync
            url = (request.form.get("url") or "").strip().rstrip("/")
            if url.startswith("https://") and url.endswith(".supabase.co"):
                config.save({"supabase_url": url})
            n = sum(sync.set_api_key(w, request.form.get(w)) for w in ("publishable", "secret"))
            shown = f"키 {n}개를 저장했습니다(윈도우 자격 증명 관리자)." if n else "주소를 저장했습니다."
        elif act == "sb_test":
            from . import sync
            ok, msg = sync.test_connection()
            shown = ("연결 시험 성공: " if ok else "연결 시험 실패: ") + msg
        elif act == "sb_toggle":
            on = request.form.get("on") == "1"
            config.save({"sync_enabled": on})
            if on:
                from . import sync
                sync.start_poll()
        elif act == "sb_push":
            from . import sync
            try:
                r = sync.push()
                shown = f"동기화 완료: {r['up']}개 올림, 옛 항목 {r['deleted']}개 지움(모두 암호문)."
            except Exception as e:
                shown = f"동기화 실패: {e}"
        elif act == "sb_del":
            from . import sync
            sync.delete_api_keys()
            config.save({"sync_enabled": False})
            shown = "Supabase 키를 지우고 동기화를 껐습니다."
        elif act == "phone_rotate":
            from . import sync
            try:
                sync.rotate_phone_keys()
                shown = "휴대폰 열쇠를 새로 바꿨습니다. 피클 app.py의 VIEW_KEY·QUEUE_KEY도 새 열쇠로 바꿔 넣어 주세요."
            except Exception as e:
                shown = f"열쇠를 바꿨지만 다시 올리기는 실패: {e}"
        elif act == "phone_keys":
            from . import sync
            shown = "보기 열쇠: " + sync.crypto_key_text("view_key") + " / 대기열 열쇠: " + sync.crypto_key_text("queue_key")
        elif act == "ocr":
            if not collector.STATE.running:
                threading.Thread(target=collector.run, kwargs={"trigger": "방 목록 다시 읽기", "ocr": True, "limit": 0},
                                 daemon=True).start()
        if not shown:
            return redirect("/settings")
    cfg = config.load()
    c = con()
    auto = store.meta_get(c, "my_name_auto", "")
    ocr_at = store.meta_get(c, "ocr_at", "")
    from . import extract_ai
    ai = {"hint": extract_ai.key_hint(), "calls": extract_ai.calls_today(c),
          "rooms": c.execute("select count(*) from ai_rooms where allowed=1").fetchone()[0]}
    from . import sync
    sb = {"pub": sync.key_hint("publishable"), "sec": sync.key_hint("secret"), "url": sync.base_url(),
          "at": store.meta_get(c, "sync_at", ""), "err": store.meta_get(c, "sync_error", "")}
    c.close()
    return page("설정", "/settings", """
<h1>설정</h1>
<form method="post" class="box"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="save">
<label for="me">내 카톡 이름</label><input type="text" id="me" name="my_name" value="{{ cfg.my_name }}" placeholder="비워 두면 자동: {{ auto or '아직 모름' }}">
<div class="mute">‘내가 마지막으로 쓴 날짜’를 셀 때 씁니다. 비워 두면 ‘나와의 채팅’ 창 제목으로 자동 파악합니다.</div>
<label for="sc">수집 시간</label><input type="text" id="sc" name="schedule" value="{{ cfg.schedule|join(', ') }}">
<div class="mute">쉼표로 구분(예: 12:30, 18:30, 01:00). 이 시각이 지나고 PC를 아래 분 이상 안 쓸 때 시작합니다.</div>
<label for="idle">PC를 안 쓴 시간(분)</label><input type="number" id="idle" name="idle_minutes" value="{{ cfg.idle_minutes }}" min="1">
<label for="mx">최대 방 수</label><input type="number" id="mx" name="max_rooms" value="{{ cfg.max_rooms }}" min="1" max="300">
<label for="rc">‘최근’ 기준(일) · 이 안에 내가 쓴 방을 먼저</label><input type="number" id="rc" name="recent_days" value="{{ cfg.recent_days }}" min="1">
<label for="qd">‘조용한 방’ 기준(일)</label><input type="number" id="qd" name="quiet_days" value="{{ cfg.quiet_days }}" min="1">
<div class="row"><button class="btn y">저장</button></div></form>
<div class="box"><b>윈도우 시작 시 자동 실행</b> <span class="pill">{{ '켜짐' if cfg.autostart else '꺼짐' }}</span>
<div class="mute">윈도우에 로그인하고 30초 뒤 톡비서가 트레이에서 조용히 시작합니다(관리자 권한 필요 없음). 이미 켜져 있으면 두 번 뜨지 않습니다.
{% if cfg.autostart and not auto_reg %}<b>· 등록이 빠져 있어요. 끄기 → 켜기를 다시 눌러 주세요.</b>{% endif %}</div>
<form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="autostart">
<input type="hidden" name="on" value="{{ '0' if cfg.autostart else '1' }}"><button class="btn y">{{ '끄기' if cfg.autostart else '켜기' }}</button></form></div>
{% if shown and not rec and not phk %}<div class="box" role="status"><b>{{ shown }}</b></div>{% endif %}
<div class="box"><b>Claude AI 분석</b> <span class="pill">{{ ('키 ' + ai.hint) if ai.hint else '키 없음 · 규칙으로만 정리' }}</span>
<div class="mute">대화방 화면에서 ‘AI 허락’을 켠 방({{ ai.rooms }}곳)만, 새 대화를 Claude({{ model }})에 보내 할 일·일정을 뽑습니다.
보내기 전에 전화번호·계좌·주민번호·카드번호는 가립니다. 오늘 {{ ai.calls }}번 호출.</div>
<form method="post" class="row"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="ai_key">
<input type="password" name="key" placeholder="sk-ant-로 시작하는 API 키 붙여넣기" aria-label="Claude API 키" autocomplete="off" style="border:1px solid var(--ink);padding:7px 10px;font-size:15px;border-radius:5px;width:min(100%,360px)"><button class="btn y">키 저장</button></form>
<div class="row"><form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="ai_test"><button class="btn">연결 시험</button></form>
<form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="ai_key_del"><button class="btn">키 지우기</button></form></div>
<form method="post" class="row"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="ai_limit">
<label for="lim" style="margin:0">하루 호출 한도</label><input type="number" id="lim" name="limit" value="{{ cfg.ai_daily_limit }}" min="0" max="1000" style="width:100px"><button class="btn">저장</button></form></div>
<div class="box"><b>휴대폰 동기화(Supabase)</b> <span class="pill">{{ '켜짐' if cfg.sync_enabled else '꺼짐' }}</span>
<div class="mute">휴대폰(피클)에서 할 일·일정을 보고, 보낼 글을 PC로 넘기는 통로입니다. 올라가는 것은 모두 암호문이고 대화 원본은 올리지 않습니다.
마지막 동기화 {{ sb.at|t or '없음' }}{{ (' · 최근 오류: ' + sb.err) if sb.err else '' }}</div>
<div class="mute">처음 한 번: Supabase → SQL Editor에 app\\supabase\\setup.sql 내용을 붙여 넣고 Run.
키 위치: Supabase → Project Settings → API Keys → <b>Publishable key</b>(sb_publishable_…)와 <b>Secret key</b>(sb_secret_…, Reveal 누른 뒤 복사).</div>
<form method="post" class="row"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="sb_keys">
<input type="text" name="url" value="{{ sb.url }}" aria-label="Supabase 주소" style="width:min(100%,360px)">
<input type="password" name="publishable" placeholder="{{ ('Publishable 저장됨 ' + sb.pub) if sb.pub else 'Publishable key 붙여넣기' }}" aria-label="Publishable key" autocomplete="off" style="border:1px solid var(--ink);padding:7px 10px;font-size:15px;border-radius:5px;width:min(100%,300px)">
<input type="password" name="secret" placeholder="{{ 'Secret 저장됨' if sb.sec else 'Secret key 붙여넣기' }}" aria-label="Secret key" autocomplete="off" style="border:1px solid var(--ink);padding:7px 10px;font-size:15px;border-radius:5px;width:min(100%,300px)">
<button class="btn y">저장</button></form>
<div class="row"><form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="sb_test"><button class="btn">연결 시험</button></form>
<form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="sb_toggle">
<input type="hidden" name="on" value="{{ '0' if cfg.sync_enabled else '1' }}"><button class="btn y">{{ '동기화 끄기' if cfg.sync_enabled else '동기화 켜기' }}</button></form>
<form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="sb_push"><button class="btn">지금 동기화</button></form>
<form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="sb_del"><button class="btn">키 지우기</button></form></div>
<form method="post" class="row"><input type="hidden" name="token" value="{{ token }}"><button class="btn" name="act" value="phone_keys">휴대폰용 열쇠 보기</button>
<span class="mute">4단계에서 피클에 옮겨 넣을 때만 누르세요. 다른 사람에게 보이지 않게 주의.</span>
<button class="btn" name="act" value="phone_rotate" onclick="return confirm('휴대폰 열쇠를 새로 바꿀까요? 피클 app.py에도 새 열쇠를 다시 넣어야 합니다.')">휴대폰 열쇠 바꾸기</button>
{% if shown and phk %}<code style="font-size:13px;word-break:break-all">{{ shown }}</code>{% endif %}</form></div>
<div class="box"><b>방 목록</b> <span class="mute">마지막 OCR {{ ocr_at|t or '없음' }} · 하루에 한 번 자동으로 다시 읽습니다</span>
<form method="post" class="inline"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="ocr"><button class="btn y">방 목록 지금 다시 읽기</button></form>
<div class="mute">카톡 창을 넓게(가로 1000px 이상) 두고, 채팅 목록 필터를 ‘전체’로 해 주세요.</div></div>
<div class="box"><b>저장소</b> <span class="pill">{{ '암호화됨(SQLCipher)' if enc else '암호화 안 됨' }}</span>
<div class="mute">열쇠는 윈도우 자격 증명 관리자에 있습니다. 복구 코드는 종이에 적어 두세요.</div>
<form method="post" class="row"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="recovery"><button class="btn y">복구 코드 보기</button>
{% if shown and rec %}<code style="font-size:16px">{{ shown }}</code>{% endif %}</form>
<form method="post" class="row"><input type="hidden" name="token" value="{{ token }}"><input type="hidden" name="act" value="restore">
<input type="text" name="code" placeholder="복구 코드(XXXX-XXXX-…)" aria-label="복구 코드" autocomplete="off"><button class="btn">열쇠 되살리기</button></form></div>
""", cfg=cfg, auto=auto, ocr_at=ocr_at, enc=store.ENCRYPTED, shown=shown, ai=ai, model=extract_ai.MODEL, rec=request.form.get("act") == "recovery",
        phk=request.form.get("act") == "phone_keys", sb=sb, auto_reg=autostart_registered())


# ---------- 자동 실행 ----------
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def autostart_command():
    import os
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --autostart'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw}" "{os.path.join(config.APP_DIR, "run.py")}" --autostart'


def autostart_registered():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, "TalkBiseo")[0] == autostart_command()
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "TalkBiseo", 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, "TalkBiseo")
            except FileNotFoundError:
                pass


def serve(port):
    from werkzeug.serving import make_server
    srv = make_server("127.0.0.1", port, app, threaded=True)
    srv.serve_forever()
