# -*- coding: utf-8 -*-
"""경로와 설정(data/settings.json)."""
import json
import os
import sys
import threading

if getattr(sys, "frozen", False):  # PyInstaller exe (app\dist\TalkBiseo\TalkBiseo.exe)
    APP_DIR = os.path.dirname(sys.executable)
    up = os.path.dirname(os.path.dirname(APP_DIR))
    if os.path.isdir(os.path.join(up, "talkbiseo")):  # 개발 폴더 안에서 빌드했으면 같은 data 폴더를 씀
        APP_DIR = up
else:
    APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("TALKBISEO_DATA") or os.path.join(APP_DIR, "data")  # 시험은 복사본 폴더를 가리킬 수 있음
os.makedirs(DATA, exist_ok=True)
os.environ.setdefault("TALKBISEO_DATA", DATA)

DEFAULTS = {
    "my_name": "",              # 비우면 자동 파악
    "schedule": ["12:30", "18:30", "01:00"],
    "idle_minutes": 5,
    "max_rooms": 300,
    "recent_days": 30,
    "quiet_days": 182,
    "gap_seconds": [2, 4],
    "recollect_hours": 2,       # 이 시간 안에 수집한 방은 이번 회차에서 건너뜀(중단 후 이어하기)
    "ocr_refresh_hours": 24,    # 방 목록 OCR 다시 읽는 주기
    "autostart": False,
    "port": 8765,
    "ai_daily_limit": 50,
    "sync_enabled": False,      # 휴대폰 동기화(Supabase) 켜기
    "supabase_url": "",        # 내 Supabase 프로젝트 주소(설정 화면에서 입력)
}

_lock = threading.Lock()
PATH = os.path.join(DATA, "settings.json")


def load():
    with _lock:
        s = dict(DEFAULTS)
        try:
            with open(PATH, encoding="utf-8") as f:
                s.update(json.load(f))
        except (FileNotFoundError, ValueError):
            pass
        return s


def save(new):
    with _lock:
        s = dict(DEFAULTS)
        try:
            with open(PATH, encoding="utf-8") as f:
                s.update(json.load(f))
        except (FileNotFoundError, ValueError):
            pass
        s.update(new)
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
        return s
