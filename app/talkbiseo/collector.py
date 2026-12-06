# -*- coding: utf-8 -*-
"""수집 엔진: 방 목록(OCR + 이름 맞춤 + 직접 등록) → 방마다 열어 복사 → 정리 → 저장.
메시지를 보내거나 입력창에 글을 넣지 않는다."""
import datetime as dt
import json
import os
import random
import threading
import time
import traceback

from . import config, kakao, store
from . import pocbase as pb


class State:
    def __init__(self):
        self.running = False
        self.paused = False
        self.phase = ""
        self.done = 0
        self.planned = 0
        self.message = ""
        self.stop = threading.Event()
        self.lock = threading.Lock()


STATE = State()
LOG = os.path.join(config.DATA, "collector.log")


def log(*a):
    line = f"{store.now()} " + " ".join(str(x) for x in a)
    STATE.message = line[20:]
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def idle_seconds():
    import ctypes
    return (ctypes.windll.kernel32.GetTickCount() - pb.last_input()) / 1000.0


def request_stop(reason="멈춤 버튼"):
    STATE.stop_reason = reason
    STATE.stop.set()


# ---------- 방 목록 ----------
MANUAL_JSON = os.path.join(config.DATA, "rooms_manual.json")


def manual_names():
    try:
        with open(MANUAL_JSON, encoding="utf-8") as f:
            return list(json.load(f))
    except (FileNotFoundError, ValueError):
        return []


def write_manual(names):
    with open(MANUAL_JSON, "w", encoding="utf-8") as f:
        json.dump(sorted(set(names)), f, ensure_ascii=False, indent=1)


def import_manual(con):
    for n in manual_names():
        store.add_manual(con, n)
    con.commit()


def ocr_scan(con, force=False, max_rooms=300):
    """방 목록 OCR. 끝까지 읽었으면 True."""
    STATE.phase = "방 목록 읽는 중(OCR)"
    log("방 목록 OCR 시작")
    rc = pb.cmd_rooms_ocr(limit=max_rooms + 50, force=force)
    path = os.path.join(config.DATA, "rooms_ocr.json")
    if rc != 0 or not os.path.exists(path):
        log("방 목록 OCR 실패")
        return False
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    from . import names
    existing = con.execute("select id, name, ocr_name from rooms").fetchall()
    seen = set()
    for i, r in enumerate(data["rooms"]):
        n = r.get("name")
        if not n or n.startswith("(광고)"):
            continue
        hit = con.execute("select id from rooms where ocr_name=? or name=?", (n, n)).fetchone()
        if not hit:  # 같은 방이 이번에 조금 다르게 읽힘 → 기존 방에 붙인다
            best = max(existing, key=lambda e: max(names.sim(n, e["ocr_name"] or ""), names.sim(n, e["name"])), default=None)
            if best is not None and max(names.sim(n, best["ocr_name"] or ""), names.sim(n, best["name"])) >= 0.9:
                hit = best
        if hit:
            con.execute("update rooms set list_when=?, list_order=?, updated=? where id=?",
                        (r.get("when") or "", i, store.now(), hit[0]))
            seen.add(hit[0])
        else:
            seen.add(store.upsert_ocr_room(con, n, r.get("when") or "", i))
    # 이번에 읽은 범위 안에 있었는데 다시 보이지 않는, 확인도 수집도 안 된 OCR 방 = 예전 가짜 칸 → 지운다
    gone = 0
    for e in con.execute("select id, list_order from rooms where source='ocr' and verified=0 and last_collected is null "
                         "and coalesce(msg_count,0)=0").fetchall():
        if e["id"] not in seen and e["list_order"] is not None and e["list_order"] < len(data["rooms"]) - 20:
            con.execute("delete from rooms where id=?", (e["id"],))
            gone += 1
    if gone:
        log(f"다시 보이지 않는 가짜 칸 {gone}개 정리")
    store.meta_set(con, "ocr_at", store.now())
    store.meta_set(con, "ocr_count", str(len(data["rooms"])))
    con.commit()
    log(f"방 목록 OCR {len(data['rooms'])}개")
    return True


# ---------- 내 이름 ----------
def my_name(con):
    cfg = config.load()
    return cfg.get("my_name") or store.meta_get(con, "my_name_auto", "") or ""


def detect_my_name(con):
    """'나와의 채팅'(방 제목 = 유일한 보낸 사람)을 우선, 없으면 가장 많은 방에 등장하는 이름(3곳 이상)."""
    cands = con.execute("select sender, count(distinct room_id) c from messages group by sender order by c desc limit 10").fetchall()
    for s, c in cands:
        # 채널(가게·서비스) 방도 '방 제목 = 유일한 보낸 사람'이라, 다른 방 2곳 이상에도 글을 쓴 이름만 인정
        if c < 3:
            continue
        r = con.execute("select id from rooms where name=?", (s,)).fetchone()
        if r:
            senders = con.execute("select count(distinct sender) from messages where room_id=?", (r[0],)).fetchone()[0]
            if senders == 1:
                return s, "나와의 채팅"
    if cands and cands[0][1] >= 3 and (len(cands) == 1 or cands[0][1] > cands[1][1]):
        return cands[0][0], "가장 많은 방에 등장"
    return "", ""


# ---------- 계획 ----------
def plan(con, limit):
    cfg = config.load()
    today = dt.date.today()
    recent = (today - dt.timedelta(days=cfg["recent_days"])).isoformat()
    skip_after = (dt.datetime.now() - dt.timedelta(hours=cfg["recollect_hours"])).isoformat(timespec="seconds")
    rows = con.execute("select * from rooms where status='collect' and fail_count < 3").fetchall()
    todo = [r for r in rows if not (r["last_collected"] and r["last_collected"] >= skip_after)]

    def key(r):
        mine = r["my_last_at"] or ""
        grp = 0 if mine >= recent else (1 if not r["last_collected"] else 2)
        lm = r["last_msg_at"] or ""
        return (grp, r["list_order"] if r["list_order"] is not None else 99999, "".join(chr(0x10FFFF - ord(c)) for c in lm))

    todo.sort(key=key)
    return todo[:limit]


# ---------- 실행 ----------
def run(trigger="지금 수집", limit=None, force=False, ocr=None):
    """수집 1회. force=True면 사용자 입력 감지를 무시(시험용)."""
    if not STATE.lock.acquire(blocking=False):
        return "이미 수집 중"
    # 다른 프로세스(트레이 앱과 시험 명령 등)가 동시에 수집하지 않게 파일 잠금
    import msvcrt
    lockf = open(os.path.join(config.DATA, "collect.lock"), "a+")
    try:
        lockf.seek(0)
        msvcrt.locking(lockf.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        lockf.close()
        STATE.lock.release()
        return "다른 프로그램이 수집 중"
    STATE.running, STATE.done, STATE.planned = True, 0, 0
    STATE.stop.clear()
    STATE.stop_reason = ""
    cfg = config.load()
    limit = cfg["max_rooms"] if limit is None else min(limit, cfg["max_rooms"])  # 0 = 방 목록만 읽기
    con = store.connect()
    run_id = con.execute("insert into runs(started, trigger, status) values(?,?,?)", (store.now(), trigger, "진행")).lastrowid
    con.commit()
    status, note, new_total, failed, t0 = "완료", "", 0, 0, time.time()
    fails = {}
    opened_by_me = []
    popup_skips = []  # 우리가 연 방에서 뜬 위험 창 때문에 건너뛴 방의 창 종류
    try:
        pb._dpi_aware()
        kakao.check_ready()
        import_manual(con)
        base = pb.last_input()

        def interrupted(popups=True):
            if STATE.stop.is_set():
                return STATE.stop_reason or "멈춤"
            if STATE.paused:
                return "일시정지"
            # force는 방 목록 OCR(창을 열지 않음)에만 적용. 방을 여는 동안에는 항상 입력 감지로 멈춘다
            # (사람이 타자 치는 중에 채팅창이 앞으로 나오면 입력이 그 방으로 들어갈 수 있으므로)
            if pb.last_input() != base:
                return "사용자 입력 감지"
            if popups:
                p = kakao.wait_no_popups()
                if p:
                    return f"카톡에 다른 창이 떠 있음 {p}"
            return ""

        def room_popup(hw):
            """방을 연 뒤 위험한 창 확인. 없으면 ''.
            우리가 연 방(hw)에서 뜬 것이면 그 방만 닫고 'skip:창 종류', 그 밖이면 멈춤 사유(사용자 창은 닫지 않음)."""
            p = kakao.wait_popup_scan(timeout=4)
            if not p:
                return ""
            if hw and hw in opened_by_me and all(x["room"] == hw for x in p):
                kinds = ";".join(f"{x['desc'][0]}/{x['desc'][2]}" for x in p)
                kakao.close_window(hw)
                opened_by_me.remove(hw)
                time.sleep(2.0)
                rest = kakao.wait_popup_scan(timeout=4)
                return "skip:" + kinds + (" (방을 닫아도 남음)" if rest else "")
            return f"카톡에 다른 창이 떠 있음 {[x['desc'] for x in p]}"

        # 1) 방 목록
        ocr_at = store.meta_get(con, "ocr_at")
        stale = not ocr_at or (dt.datetime.now() - dt.datetime.fromisoformat(ocr_at)).total_seconds() > cfg["ocr_refresh_hours"] * 3600
        if ocr if ocr is not None else stale:
            ok = ocr_scan(con, force=force, max_rooms=cfg["max_rooms"])
            r = "" if force else interrupted()
            if r or not ok:
                raise kakao.Unsafe(r or "방 목록 OCR 실패")
        base = pb.last_input()  # 방 열기 단계의 기준점
        # 2) 계획
        todo = plan(con, limit)
        STATE.planned = len(todo)
        con.execute("update runs set planned=? where id=?", (len(todo), run_id))
        con.commit()
        log(f"수집 시작({trigger}) 대상 {len(todo)}곳")
        me = my_name(con)
        quiet_cut = (dt.date.today() - dt.timedelta(days=cfg["quiet_days"])).isoformat()
        # 3) 방마다
        for i, room in enumerate(todo):
            r = interrupted()
            if r:
                status, note = "중단", r
                break
            STATE.phase = f"방 {i + 1}/{len(todo)}"
            rid, name = room["id"], room["name"]
            hw, title, new, how = kakao.resolve_and_open(name)
            if hw and new:
                opened_by_me.append(hw)
            r = interrupted(popups=False)
            if r:  # 여는 사이 사용자가 움직였으면 복사하지 않고 바로 닫음(finally에서 닫힘)
                status, note = "중단", r
                break
            r = room_popup(hw)
            if r.startswith("skip:"):
                popup_skips.append(r[5:])
                failed += 1
                fails["팝업으로 건너뜀"] = fails.get("팝업으로 건너뜀", 0) + 1
                con.execute("update rooms set fail_count=fail_count+1, fail_kind=?, updated=? where id=?",
                            ("팝업으로 건너뜀", store.now(), rid))
                con.commit()
                log(f"건너뜀 #{rid}: 이 방에서 뜬 창 {r[5:]}")
                if len(popup_skips) >= 3:
                    status, note = "중단", "팝업 때문에 3곳을 건너뛰어 멈춤"
                    break
                continue
            if r:
                status, note = "중단", r
                break
            if not hw:
                failed += 1
                fails[how] = fails.get(how, 0) + 1
                con.execute("update rooms set fail_count=fail_count+1, fail_kind=?, updated=? where id=?", (how, store.now(), rid))
                con.commit()
                log(f"열기 실패 #{rid}: {how}")
            else:
                if title != name or not room["verified"]:
                    rid = store.set_verified_name(con, rid, title)
                if new:
                    time.sleep(1.2)  # 새로 연 방은 대화를 불러올 시간
                text = kakao.copy_room_text(hw)
                r = room_popup(hw)  # 복사하는 사이 뜬 창
                if r.startswith("skip:"):
                    popup_skips.append(r[5:])
                    log(f"복사 뒤 창 뜸 #{rid}: {r[5:]}")
                    if len(popup_skips) >= 3:
                        status, note = "중단", "팝업 때문에 3곳을 건너뛰어 멈춤"
                        break
                elif r:
                    status, note = "중단", r
                    break
                if new and hw in opened_by_me:
                    time.sleep(0.3)
                    kakao.close_window(hw)
                    opened_by_me.remove(hw)
                msgs = pb.parse(text) if text else []
                n = store.save_messages(con, rid, msgs)
                new_total += n
                if not me:
                    me, why = detect_my_name(con)
                    if me:
                        store.meta_set(con, "my_name_auto", me)
                        log(f"내 이름 자동 파악({why})")
                        for (x,) in con.execute("select id from rooms").fetchall():
                            store.refresh_room_stats(con, x, me)
                store.refresh_room_stats(con, rid, me)
                last = con.execute("select last_msg_at from rooms where id=?", (rid,)).fetchone()[0]
                st = "quiet" if last and last[:10] < quiet_cut else "collect"
                con.execute("update rooms set last_collected=?, status=?, fail_count=0, fail_kind=null, updated=? where id=?",
                            (store.now(), st, store.now(), rid))
                if not text:
                    fails["복사 0자"] = fails.get("복사 0자", 0) + 1
                con.commit()
                STATE.done = i + 1
                con.execute("update runs set rooms_done=?, new_msgs=?, failed=? where id=?", (i + 1 - failed, new_total, failed, run_id))
                con.commit()
            # 방 사이 사람 속도 간격
            gap = random.uniform(*cfg["gap_seconds"])
            end = time.time() + gap
            while time.time() < end and not interrupted():
                time.sleep(0.2)
    except kakao.Unsafe as e:
        status, note = "중단", str(e)
        log("중단:", e)
    except Exception as e:
        status, note = "오류", f"{type(e).__name__}: {e}"
        log("오류:", traceback.format_exc())
    finally:
        for hw in opened_by_me:
            kakao.close_window(hw)
        try:
            kakao.clear_search()
        except Exception:
            pass
        if fails:
            note = (note + " " if note else "") + "실패유형 " + json.dumps(fails, ensure_ascii=False)
        if popup_skips:
            note += " 건너뛴 창 " + json.dumps(popup_skips, ensure_ascii=False)
        con.execute("update runs set ended=?, status=?, note=?, new_msgs=?, failed=? where id=?",
                    (store.now(), status, note, new_total, failed, run_id))
        con.commit()
        con.close()
        log(f"수집 {status}: 방 {STATE.done}/{STATE.planned}, 새 메시지 {new_total}, 실패 {failed}, {time.time() - t0:.0f}초 {note}")
        STATE.running = False
        STATE.phase = ""
        try:
            lockf.seek(0)
            msvcrt.locking(lockf.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        lockf.close()
        STATE.lock.release()
    if limit:  # 방 목록만 읽은 경우는 제외. 수집이 끝날 때마다 할 일·일정 후보 정리
        try:
            from . import extract
            threading.Thread(target=extract.run_all, daemon=True).start()
        except Exception:
            log("정리 시작 실패:", traceback.format_exc())
    return status
