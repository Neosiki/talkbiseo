# -*- coding: utf-8 -*-
"""톡비서 실행.
  (보통)              트레이 상주 + 화면(127.0.0.1) + 예약 수집
  --open              시작하면서 화면 열기
  --collect N         화면 없이 방 N곳만 한 번 수집(시험용) [--force: 입력 감지 무시] [--ocr: 방 목록 먼저 다시 읽기]
  --no-tray           트레이 없이(시험용)
"""
import argparse
import os
import socket
import sys
import threading
import webbrowser

from . import collector, config, scheduler, store


def port_in_use(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


_MUTEX = None


def single_instance():
    """톡비서가 하나만 돌게(윈도우 이름 있는 뮤텍스). 이미 있으면 False."""
    global _MUTEX
    import ctypes
    k = ctypes.windll.kernel32
    k.CreateMutexW.restype = ctypes.c_void_p
    _MUTEX = k.CreateMutexW(None, False, "Local\\TalkBiseoSingleInstance")
    return k.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def _log_to_file():
    """창 없는 exe·pythonw에서는 표준 출력이 없어 웹 서버가 죽는다 → data\\app.log로 보냄. 스레드 오류도 기록."""
    if sys.stdout is None or sys.stderr is None or getattr(sys, "frozen", False):
        f = open(os.path.join(config.DATA, "app.log"), "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or f
        sys.stderr = f
        if sys.stdout is not f and getattr(sys, "frozen", False):
            sys.stdout = f

    def hook(a):
        import traceback
        print("스레드 오류:", "".join(traceback.format_exception(a.exc_type, a.exc_value, a.exc_traceback)), file=sys.stderr)

    threading.excepthook = hook


def main(argv=None):
    _log_to_file()
    ap = argparse.ArgumentParser()
    ap.add_argument("--collect", type=int)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--ocr", action="store_true")
    ap.add_argument("--open", action="store_true")
    ap.add_argument("--no-tray", action="store_true")
    ap.add_argument("--autostart", action="store_true")  # 윈도우 로그온 때 자동 실행(30초 늦게, 이미 켜져 있으면 조용히 끝)
    a = ap.parse_args(argv)
    if a.autostart:
        import time
        time.sleep(30)
    store.init()
    cfg = config.load()
    port = cfg["port"]
    if a.collect is not None:
        st = collector.run(trigger=f"시험 {a.collect}곳", limit=a.collect, force=a.force, ocr=True if a.ocr else None)
        print("결과:", st, "|", collector.STATE.message)
        return 0
    if not single_instance() or port_in_use(port):  # 이미 실행 중
        if not a.autostart:  # 직접 실행했으면 화면만 열어 줌, 자동 실행이면 조용히 끝
            webbrowser.open(f"http://127.0.0.1:{port}/")
        return 0
    from . import ui, web
    threading.Thread(target=web.serve, args=(port,), daemon=True).start()
    scheduler.Scheduler().start()
    threading.Thread(target=ui.overlay_loop, daemon=True).start()
    from . import sync
    sync.start_poll()  # 동기화가 켜져 있을 때만 30초마다 보내기 대기열 확인
    if a.open:
        webbrowser.open(f"http://127.0.0.1:{port}/")
    stop = threading.Event()
    if a.no_tray:
        stop.wait()
    else:
        ui.run_tray(port, stop.set)
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
