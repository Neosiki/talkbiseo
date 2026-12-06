# -*- coding: utf-8 -*-
"""예약 수집: 설정 시각이 지났고 PC를 N분 이상 안 쓰면 시작. 중단되면 다음 빈 시간에 이어서."""
import datetime as dt
import threading
import time

from . import collector, config, store


def _slots(cfg, now):
    out = []
    for s in cfg["schedule"]:
        try:
            h, m = map(int, s.split(":"))
        except ValueError:
            continue
        for d in (now.date() - dt.timedelta(days=1), now.date()):
            out.append(dt.datetime.combine(d, dt.time(h, m)))
    return sorted(out)


def latest_slot(cfg, now=None):
    now = now or dt.datetime.now()
    past = [s for s in _slots(cfg, now) if s <= now]
    return past[-1] if past else None


def next_slot(cfg, now=None):
    now = now or dt.datetime.now()
    fut = []
    for s in cfg["schedule"]:
        try:
            h, m = map(int, s.split(":"))
        except ValueError:
            continue
        t = dt.datetime.combine(now.date(), dt.time(h, m))
        fut.append(t if t > now else t + dt.timedelta(days=1))
    return min(fut) if fut else None


def init_marker():
    """처음 실행 때 이미 지난 시각은 건너뛰고 다음 예약부터."""
    con = store.connect()
    if store.meta_get(con, "slot_done") is None:
        s = latest_slot(config.load())
        store.meta_set(con, "slot_done", s.isoformat() if s else "")
        con.commit()
    con.close()


def pending(cfg):
    s = latest_slot(cfg)
    if not s:
        return None
    con = store.connect()
    done = store.meta_get(con, "slot_done", "")
    con.close()
    return s if s.isoformat() != done else None


class Scheduler(threading.Thread):
    daemon = True

    def run(self):
        init_marker()
        while True:
            time.sleep(15)
            try:
                cfg = config.load()
                if collector.STATE.paused or collector.STATE.running:
                    continue
                s = pending(cfg)
                if s and collector.idle_seconds() >= cfg["idle_minutes"] * 60:
                    st = collector.run(trigger=f"예약 {s:%H:%M}")
                    if st == "완료":
                        con = store.connect()
                        store.meta_set(con, "slot_done", s.isoformat())
                        con.commit()
                        con.close()
            except Exception as e:  # 예약 스레드는 죽지 않게
                collector.log("예약 오류:", e)
