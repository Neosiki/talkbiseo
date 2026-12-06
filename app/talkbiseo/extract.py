# -*- coding: utf-8 -*-
"""정리(할 일·일정 후보 뽑기): 규칙 → (허락한 방만) Claude. 수집이 끝날 때마다 + '지금 정리' 버튼."""
import threading

from . import config, extract_rules, store

_lock = threading.Lock()


def my_name(con):
    return config.load().get("my_name") or store.meta_get(con, "my_name_auto", "") or ""


def dm_rooms(con):
    """1:1 방으로 볼 만한 방: 보낸 사람이 2명 이하이고 제목에 쉼표가 없는 방."""
    rows = con.execute("select r.id, r.name, count(distinct m.sender) n from rooms r join messages m on m.room_id=r.id "
                       "group by r.id").fetchall()
    return {r["id"] for r in rows if r["n"] <= 2 and "," not in (r["name"] or "")}


def channel_rooms(con, me):
    """채널(가게·서비스) 방: 글쓴이가 한 명뿐이고 그게 내가 아닌 방."""
    rows = con.execute("select room_id, min(sender) s, count(distinct sender) n from messages group by room_id").fetchall()
    return {r[0] for r in rows if r[2] == 1 and r[1] != me}


def save_items(con, items, source):
    now, new = store.now(), 0
    for it in items:
        key = it.get("key") or extract_rules.norm_key(it)
        if source != "rule":
            key = f"{source}|{key}"
        cur = con.execute(
            "insert or ignore into items(key, kind, text, due_date, due_time, place, room_id, msg_rowid, msg_at, sender, "
            "confidence, source, status, created, updated) values(?,?,?,?,?,?,?,?,?,?,?,?,'open',?,?)",
            (key, it["kind"], it["text"], it.get("due_date"), it.get("due_time"), it.get("place") or "",
             it["room_id"], it.get("msg_rowid"), it.get("msg_at"), it.get("sender"), it.get("confidence", 0.5),
             source, now, now))
        new += cur.rowcount
    return new


def run_rules(con, full=False):
    """지난 정리 이후 새 메시지만(full이면 전부) 규칙으로. 새 항목 수 {kind: n}."""
    last = 0 if full else int(store.meta_get(con, "rules_rowid", "0") or 0)
    rows = con.execute("select m.rowid, m.room_id, m.at, m.sender, m.text from messages m join rooms r on r.id=m.room_id "
                       "where m.rowid>? and r.status<>'exclude' order by m.rowid", (last,)).fetchall()
    if not rows:
        return {}
    msgs = [dict(rowid=r[0], room_id=r[1], at=r[2], sender=r[3], text=r[4]) for r in rows]
    me = my_name(con)
    items = extract_rules.extract(msgs, me, dm_rooms(con), channel_rooms(con, me))
    counts = {}
    for it in items:
        if save_items(con, [it], "rule"):
            counts[it["kind"]] = counts.get(it["kind"], 0) + 1
    store.meta_set(con, "rules_rowid", str(max(r[0] for r in rows)))
    con.commit()
    return counts


def _norm(t):
    import re
    return re.sub(r"[^가-힣A-Za-z0-9]", "", t or "")


def merged_ids(con, iid):
    import json
    try:
        return json.loads(store.meta_get(con, f"merge:{iid}", "[]") or "[]")
    except ValueError:
        return []


def merge_similar(con):
    """같은 종류에서 글이 같거나 거의 같은(정규화 후 0.9 이상) 남은 항목을 하나로.
    남긴 항목 id → 합친 항목 id 목록은 meta 'merge:<id>'에, 합친 항목은 status='merged'. 합친 수."""
    import json
    from difflib import SequenceMatcher
    # 남긴 항목이 지워졌으면(AI 결과로 바뀜 등) 합쳤던 항목을 다시 살림
    alive = {r[0] for r in con.execute("select id from items")}
    ref = set()
    for k, v in con.execute("select k, v from meta where k like 'merge:%'").fetchall():
        if int(k[6:]) in alive:
            ref.update(json.loads(v or "[]"))
        else:
            con.execute("delete from meta where k=?", (k,))
    for (iid,) in con.execute("select id from items where status='merged'").fetchall():
        if iid not in ref:
            con.execute("update items set status='open' where id=?", (iid,))
    rows = con.execute("select id, kind, text, due_date, confidence, source, msg_at from items "
                       "where status='open' and source<>'manual' order by kind, "
                       "(source='ai') desc, confidence desc, msg_at").fetchall()
    keep, n = [], 0
    for r in rows:
        t = _norm(r["text"])
        if not t:
            continue
        hit = None
        for k in keep:
            if k["kind"] != r["kind"] or (k["due"] and r["due_date"] and k["due"] != r["due_date"]):
                continue
            a, b = k["t"], t
            if a == b or (min(len(a), len(b)) / max(len(a), len(b)) >= 0.8 and SequenceMatcher(None, a, b).ratio() >= 0.9):
                hit = k
                break
        if hit is None:
            keep.append({"id": r["id"], "kind": r["kind"], "t": t, "due": r["due_date"]})
            continue
        ids = merged_ids(con, hit["id"])
        ids.append(r["id"])
        store.meta_set(con, f"merge:{hit['id']}", json.dumps(ids))
        con.execute("update items set status='merged', updated=? where id=?", (store.now(), r["id"]))
        n += 1
    con.commit()
    return n


def run_all(trigger="수집 뒤"):
    """규칙 + (키가 있고 허락한 방이 있으면) Claude. 결과 요약 dict."""
    if not _lock.acquire(blocking=False):
        return {"note": "이미 정리 중"}
    try:
        con = store.connect()
        con.executescript(store.SCHEMA)
        res = {"rules": run_rules(con)}
        try:
            from . import extract_ai
            res["ai"] = extract_ai.run(con)
        except Exception as e:  # AI 쪽 문제로 규칙 결과까지 잃지 않게
            res["ai"] = {"error": f"{type(e).__name__}: {e}"}
        res["merged"] = merge_similar(con)
        try:
            from . import sync
            sync.after_extract()
        except Exception:
            pass
        store.meta_set(con, "extract_at", store.now())
        con.commit()
        con.close()
        return res
    finally:
        _lock.release()
