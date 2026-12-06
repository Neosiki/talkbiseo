# -*- coding: utf-8 -*-
"""화면 점검: 각 메뉴가 열리는지, 검색이 되는지, 토큰 없는 요청을 막는지. (대화 내용은 출력하지 않음)"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from talkbiseo import store, web  # noqa: E402

c = web.app.test_client()
for path in ["/", "/rooms", "/rooms?f=fail", "/rooms?f=quiet", "/calendar", "/calendar?ym=2026-11", "/search",
             "/todo", "/plans", "/send", "/settings", "/status.json"]:
    r = c.get(path)
    print(f"{path:22s} {r.status_code} {len(r.data):6d}바이트")
con = store.connect()
rid = con.execute("select id from rooms where msg_count>0 limit 1").fetchone()[0]
d = con.execute("select substr(at,1,10) from messages order by at desc limit 1").fetchone()[0]
# 검색어: 저장된 메시지에서 흔한 3글자, 2글자 조각을 자동으로 골라 씀(출력하지 않음)
texts = [r[0] for r in con.execute("select text from messages where length(text)>6 limit 200")]
q3 = next((t[i:i + 3] for t in texts for i in range(len(t) - 3) if t[i:i + 3].strip() and " " not in t[i:i + 3]), "그리고")
q2 = q3[:2]
con.close()
print(f"{'/room/<id>':22s} {c.get(f'/room/{rid}').status_code}")
print(f"{'/day/<date>':22s} {c.get(f'/day/{d}').status_code}")
c.get("/search", query_string={"q": "준비"})  # 연결 하나 미리 열어 둠
for q in (q3, q2):
    t0 = time.perf_counter()
    r = c.get("/search", query_string={"q": q})
    ms = (time.perf_counter() - t0) * 1000
    body = r.data.decode("utf-8")
    import re
    m = re.search(r"결과 (\d+)건 · (\d+)개 방 · (\d+)ms", body)
    print(f"검색 {len(q)}글자: {r.status_code}, 결과 {m.group(1)}건 {m.group(2)}개 방, 검색 {m.group(3)}ms, 화면 포함 {ms:.0f}ms, 강조 {'<mark>' in body}")
# 같은 검색을 저장소에서 직접 20번
con = store.connect()
t0 = time.perf_counter()
for _ in range(20):
    store.search(con, q3)
print(f"저장소 검색 평균 {(time.perf_counter() - t0) / 20 * 1000:.1f}ms (메시지 {con.execute('select count(*) from messages').fetchone()[0]}개)")
con.close()
r = c.post("/collect", data={"token": "wrong"})
print("토큰 없는 수집 요청 막힘:", r.status_code == 403)
