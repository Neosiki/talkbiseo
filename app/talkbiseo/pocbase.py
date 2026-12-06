# -*- coding: utf-8 -*-
"""톡비서 0단계 검증 시제품.

PC 카카오톡에서
  1) 창과 화면 구조를 찾을 수 있는지   (check)
  2) 대화방 목록을 읽을 수 있는지       (rooms)
  3) 방 하나를 열어 대화를 복사·저장할 수 있는지 (read "방 이름")
  4) 입력창에 초안만 띄울 수 있는지(전송 안 함) (draft "방 이름" "글")
  5) 방 목록을 화면 캡처 + 윈도우 OCR로 읽기   (rooms-ocr)
  6) OCR 이름으로 위쪽 방이 열리는지 확인     (rooms-verify [개수])
  7) 방 직접 등록                             (rooms add "이름" / rooms remove "이름" / rooms list)
를 확인한다. 결과는 같은 폴더의 output 폴더에만 저장한다.

필요: Windows, PC 카카오톡 로그인 상태, Python 3.9+, pip install pywin32 pywinauto
"""
import ctypes
import datetime as dt
import hashlib
import os
import re
import sqlite3
import sys
import time

import win32api
import win32clipboard
import win32con
import win32gui
import win32process

KAKAO_TITLE = "카카오톡"
BASE = os.path.dirname(os.path.abspath(__file__))  # ocr.ps1 위치
# 톡비서 앱: 결과는 TALKBISEO_DATA(앱 data 폴더)에 저장
OUT = os.environ.get("TALKBISEO_DATA") or os.path.join(BASE, "output")
os.makedirs(OUT, exist_ok=True)


def log(*a):
    print(*a, flush=True)


# ---------- 창 찾기 ----------
def find_main():
    hwnd = win32gui.FindWindow(None, KAKAO_TITLE)
    if hwnd:
        return hwnd
    found = []

    def cb(h, _):
        if win32gui.GetClassName(h).startswith("EVA_Window") and win32gui.GetWindowText(h) == KAKAO_TITLE:
            found.append(h)
        return True

    win32gui.EnumWindows(cb, None)
    return found[0] if found else 0


def children(hwnd):
    out = []

    def cb(h, _):
        out.append(h)
        return True

    try:
        win32gui.EnumChildWindows(hwnd, cb, None)
    except Exception:
        pass
    return out


def desc(h):
    return f"{h:#x} class={win32gui.GetClassName(h)!r} text={win32gui.GetWindowText(h)!r}"


def dump_tree(hwnd, f, depth=0):
    child = win32gui.FindWindowEx(hwnd, None, None, None)
    while child:
        f.write("  " * depth + desc(child) + "\n")
        dump_tree(child, f, depth + 1)
        child = win32gui.FindWindowEx(hwnd, child, None, None)


# ---------- 키 보내기 (창에 직접, 실제 키보드는 건드리지 않음) ----------
def post_key(hwnd, key, mods=()):
    if not win32gui.IsWindow(hwnd):
        return False
    tid = win32process.GetWindowThreadProcessId(hwnd)[0]
    lparam = win32api.MAKELONG(0, win32api.MapVirtualKey(key, 0))
    if not mods:
        win32api.PostMessage(hwnd, win32con.WM_KEYDOWN, key, lparam)
        time.sleep(0.02)
        win32api.PostMessage(hwnd, win32con.WM_KEYUP, key, lparam | 0xC0000000)
        return True
    user32 = ctypes.windll.user32
    new, old = (ctypes.c_ubyte * 256)(), (ctypes.c_ubyte * 256)()
    win32process.AttachThreadInput(win32api.GetCurrentThreadId(), tid, True)
    try:
        user32.GetKeyboardState(ctypes.byref(old))
        for m in mods:
            new[m] |= 128
        user32.SetKeyboardState(ctypes.byref(new))
        time.sleep(0.02)
        win32api.PostMessage(hwnd, win32con.WM_KEYDOWN, key, lparam)
        time.sleep(0.02)
        win32api.PostMessage(hwnd, win32con.WM_KEYUP, key, lparam | 0xC0000000)
        time.sleep(0.02)
        user32.SetKeyboardState(ctypes.byref(old))
    finally:
        win32process.AttachThreadInput(win32api.GetCurrentThreadId(), tid, False)
    return True


# ---------- 클립보드 ----------
def clip_get():
    for _ in range(5):
        try:
            win32clipboard.OpenClipboard()
            try:
                if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                    return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                return ""
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            time.sleep(0.2)
    return ""


# 클립보드 전체 저장·되돌리기(글자·사진·파일 목록·HTML 등 메모리에 담긴 형식 모두)
_NOT_MEMORY = {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E}  # BITMAP·METAFILEPICT·PALETTE·ENHMETAFILE·OWNERDISPLAY·DSP*
_SYNTH_OK = {2}  # CF_BITMAP은 CF_DIB가 있으면 윈도우가 다시 만들어 줌


def _cb_api():
    import ctypes
    from ctypes import wintypes as wt
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.OpenClipboard.argtypes = [wt.HWND]
    u.EnumClipboardFormats.argtypes = [wt.UINT]
    u.EnumClipboardFormats.restype = wt.UINT
    u.GetClipboardData.argtypes = [wt.UINT]
    u.GetClipboardData.restype = wt.HANDLE
    u.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
    u.SetClipboardData.restype = wt.HANDLE
    k.GlobalLock.argtypes = [wt.HGLOBAL]
    k.GlobalLock.restype = wt.LPVOID
    k.GlobalUnlock.argtypes = [wt.HGLOBAL]
    k.GlobalSize.argtypes = [wt.HGLOBAL]
    k.GlobalSize.restype = ctypes.c_size_t
    k.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
    k.GlobalAlloc.restype = wt.HGLOBAL
    return ctypes, u, k


def _cb_open(u):
    for _ in range(10):
        if u.OpenClipboard(None):
            return True
        time.sleep(0.1)
    return False


def clip_snapshot():
    """([(형식, 바이트)], 되돌릴 수 없는 형식 목록). 클립보드가 비었으면 ([], [])."""
    ctypes, u, k = _cb_api()
    if not _cb_open(u):
        return None, ["열 수 없음"]
    items, bad, fmts = [], [], []
    try:
        f = u.EnumClipboardFormats(0)
        while f:
            fmts.append(f)
            f = u.EnumClipboardFormats(f)
        for f in fmts:
            if f in _NOT_MEMORY:
                if not (f in _SYNTH_OK and (8 in fmts or 17 in fmts)):
                    bad.append(f)
                continue
            h = u.GetClipboardData(f)
            if not h:
                bad.append(f)
                continue
            n = k.GlobalSize(h)
            ptr = k.GlobalLock(h)
            if not ptr:
                bad.append(f)
                continue
            try:
                items.append((f, ctypes.string_at(ptr, n)))
            finally:
                k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()
    return items, bad


def clip_restore(items):
    """clip_snapshot으로 저장한 형식들을 그대로 되돌린다. 성공하면 True."""
    if items is None:
        return False
    ctypes, u, k = _cb_api()
    if not _cb_open(u):
        return False
    try:
        u.EmptyClipboard()
        for f, data in items:
            h = k.GlobalAlloc(0x0002, max(1, len(data)))  # GMEM_MOVEABLE
            ptr = k.GlobalLock(h)
            ctypes.memmove(ptr, data, len(data))
            k.GlobalUnlock(h)
            u.SetClipboardData(f, h)  # 성공하면 메모리는 클립보드 것이 됨
        return True
    finally:
        u.CloseClipboard()


def clip_unrestorable():
    """지금 클립보드에 되돌릴 수 없는 형식이 있으면 그 목록(없으면 빈 목록)."""
    items, bad = clip_snapshot()
    return bad


def clip_set(text):
    for _ in range(5):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                if text:
                    win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
                return
            finally:
                win32clipboard.CloseClipboard()
        except Exception:
            time.sleep(0.2)


# ---------- 1) check ----------
def cmd_check():
    h = find_main()
    if not h:
        log("실패: 카카오톡 창을 찾지 못했습니다. PC 카카오톡을 켜고 로그인해 주세요.")
        return 1
    log("카카오톡 창:", desc(h), "보임" if win32gui.IsWindowVisible(h) else "숨김(트레이)")
    path = os.path.join(OUT, "tree_win32.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(desc(h) + "\n")
        dump_tree(h, f, 1)
    classes = {}
    for c in children(h):
        k = win32gui.GetClassName(c)
        classes[k] = classes.get(k, 0) + 1
    log("하위 컨트롤 종류:", classes)
    log("검색창(Edit) 후보:", len(find_search_edits(h)))
    log("구조 저장:", path)
    return 0


# ---------- 2) rooms ----------
def cmd_rooms():
    h = find_main()
    if not h:
        log("실패: 카카오톡 창 없음")
        return 1
    try:
        from pywinauto import Desktop
    except ImportError:
        log("pywinauto가 없습니다: pip install pywinauto")
        return 1
    win = Desktop(backend="uia").window(handle=h)
    names, path = [], os.path.join(OUT, "rooms_uia.txt")
    try:
        items = win.descendants(control_type="ListItem")
    except Exception as e:
        log("UIA 읽기 실패:", e)
        items = []
    for it in items:
        try:
            n = it.window_text().strip()
        except Exception:
            n = ""
        if n:
            names.append(n)
    if not names:
        # 카톡 26.x: 방 목록(ChatRoomListCtrl)이 UIA/MSAA로 이름을 내주지 않음 -> 열린 채팅창 제목으로 대신
        pid = win32process.GetWindowThreadProcessId(h)[1]

        def cb(w, _):
            if (w != h and win32gui.IsWindowVisible(w)
                    and win32process.GetWindowThreadProcessId(w)[1] == pid
                    and win32gui.FindWindowEx(w, None, "RICHEDIT50W", None)):
                t = win32gui.GetWindowText(w).strip()
                if t:
                    names.append(t)
            return True

        win32gui.EnumWindows(cb, None)
        if names:
            log(f"UIA 목록은 비어 있어, 열려 있는 채팅창 {len(names)}개의 제목으로 대신합니다.")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(names))
    log(f"방 목록 항목 {len(names)}개 읽음 (UIA). 저장: {path}")
    if not names:
        log("UIA로 방 이름을 읽지 못했습니다. 카톡 창을 열고 '채팅' 탭을 선택한 뒤 다시 시도해 보세요.")
        try:
            with open(os.path.join(OUT, "tree_uia.txt"), "w", encoding="utf-8") as f:
                for d in win.descendants()[:400]:
                    f.write(f"{d.element_info.control_type}\t{d.window_text()!r}\n")
            log("UIA 구조 저장: output\\tree_uia.txt")
        except Exception as e:
            log("UIA 구조 저장 실패:", e)
    return 0


# ---------- 방 열기 ----------
def find_search_edits(main):
    """채팅 탭 검색창 후보. 흔히 EVA_ChildWindow > 두 번째 EVA_Window > Edit."""
    cands = []
    child = win32gui.FindWindowEx(main, None, "EVA_ChildWindow", None)
    if child:
        w1 = win32gui.FindWindowEx(child, None, "EVA_Window", None)
        w2 = win32gui.FindWindowEx(child, w1, "EVA_Window", None) if w1 else 0
        for w in (w2, w1):
            if w:
                e = win32gui.FindWindowEx(w, None, "Edit", None)
                if e:
                    cands.append(e)
    for c in children(main):
        if win32gui.GetClassName(c) == "Edit" and c not in cands:
            cands.append(c)
    return cands


def open_room(room, wait=4.0):
    # 앱에서는 쓰지 않는다: 검색창 확인 없이 입력하던 옛 방식(친구 추가 창에 글이 들어간 사고). kakao.py의 안전한 함수를 쓸 것
    raise RuntimeError("pocbase.open_room 사용 금지 - kakao.open_room_safe 사용")


def _old_open_room_unused(room, wait=4.0):
    hw = win32gui.FindWindow(None, room)
    if hw:
        return hw, False
    main = find_main()
    if not main:
        raise RuntimeError("카카오톡 창 없음")
    for edit in [e for e in find_search_edits(main) if win32gui.IsWindowVisible(e)]:
        win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, room)
        time.sleep(1.0)
        post_key(edit, win32con.VK_RETURN)
        t0 = time.time()
        while time.time() - t0 < wait:
            hw = win32gui.FindWindow(None, room)
            if hw:
                win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, "")
                return hw, True
            time.sleep(0.3)
        win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, "")
    raise RuntimeError(f"'{room}' 방을 열지 못했습니다(방 이름이 정확한지 확인).")


# ---------- 3) read ----------
LINE = re.compile(r"^\[(.+?)\] \[(오전|오후) (\d{1,2}):(\d{2})\] ?(.*)$")
DATE = re.compile(r"^(\d{4})년 (\d{1,2})월 (\d{1,2})일")


def parse(text, today=None):
    day = today or dt.date.today()
    msgs = []
    blanks = 0  # 아직 어디에 속할지 모르는 빈 줄 수
    for raw in text.splitlines():
        s = raw.rstrip("\r")
        if not s.strip():
            blanks += 1
            continue
        m = DATE.match(s.strip())
        if m and not LINE.match(s):
            day = dt.date(int(m[1]), int(m[2]), int(m[3]))
            blanks = 0  # 날짜 앞 빈 줄은 구분용
            continue
        m = LINE.match(s)
        if m:
            h = int(m[3]) % 12 + (12 if m[2] == "오후" else 0)
            ts = dt.datetime.combine(day, dt.time(h, int(m[4])))
            msgs.append({"sender": m[1], "at": ts.isoformat(timespec="minutes"), "text": m[5]})
        elif msgs:
            # 메시지 안의 빈 줄은 살리고, 메시지 사이 구분용 빈 줄(다음 줄이 새 메시지/날짜)은 버린다
            msgs[-1]["text"] += "\n" * (blanks + 1) + s
        blanks = 0
    return msgs


def save(room, msgs):
    db = sqlite3.connect(os.path.join(OUT, "talk.db"))
    db.execute("""create table if not exists messages(
        id text primary key, room text, at text, sender text, text text, collected text)""")
    now, new = dt.datetime.now().isoformat(timespec="seconds"), 0
    seen = {}
    for m in msgs:
        key = f"{room}|{m['at']}|{m['sender']}|{m['text']}"
        seen[key] = seen.get(key, 0) + 1
        mid = hashlib.sha1(f"{key}|{seen[key]}".encode("utf-8")).hexdigest()
        cur = db.execute("insert or ignore into messages values(?,?,?,?,?,?)",
                         (mid, room, m["at"], m["sender"], m["text"], now))
        new += cur.rowcount
    db.commit()
    total = db.execute("select count(*) from messages where room=?", (room,)).fetchone()[0]
    db.close()
    return new, total


def cmd_read(room, keep_open=False):
    hw, opened = open_room(room)
    lst = win32gui.FindWindowEx(hw, None, "EVA_VH_ListControl_Dblclk", None)
    if not lst:
        log("실패: 대화 영역을 찾지 못했습니다.", desc(hw))
        return 1
    before = clip_get()
    clip_set("")
    time.sleep(0.3)
    post_key(lst, ord("A"), [win32con.VK_CONTROL])
    time.sleep(0.8)
    post_key(lst, ord("C"), [win32con.VK_CONTROL])
    text = ""
    for _ in range(10):
        time.sleep(0.3)
        text = clip_get()
        if text:
            break
    clip_set(before)  # 원래 클립보드 되돌리기
    if opened and not keep_open:
        win32api.PostMessage(hw, win32con.WM_CLOSE, 0, 0)
    if not text:
        log("실패: 복사된 내용이 없습니다.")
        return 1
    safe = re.sub(r'[\\/:*?"<>|]', "_", room)
    with open(os.path.join(OUT, f"raw_{safe}.txt"), "w", encoding="utf-8") as f:
        f.write(text)
    msgs = parse(text)
    new, total = save(room, msgs)
    senders = len({m["sender"] for m in msgs})
    span = f"{msgs[0]['at']} ~ {msgs[-1]['at']}" if msgs else "-"
    log(f"성공: 글자 {len(text)}자, 메시지 {len(msgs)}개 해석, 보낸 사람 {senders}명, 기간 {span}")
    log(f"저장: output\\talk.db (새로 {new}개, 이 방 누적 {total}개), 원문 output\\raw_{safe}.txt")
    if text and not msgs:
        log("주의: 복사는 됐지만 형식을 해석하지 못했습니다. 원문 파일 첫 줄 형식을 확인해 주세요.")
    return 0


# ---------- 5) rooms-ocr : 방 목록을 화면 캡처 + 윈도우 내장 OCR로 읽기 ----------
WHEN_RE = re.compile(
    r"(오전|오후)\s*\d{1,2}\s*:\s*\d{2}|어제|[월화수목금토일]요일|"
    r"\d{4}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2}\.?|\d{4}-\d{1,2}-\d{1,2}|\d{1,2}\s*월\s*\d{1,2}\s*일")
WEEK = "월화수목금토일"


def when_to_date(label, today=None):
    """방 목록의 시간 표시를 날짜로. 모르면 None."""
    today = today or dt.date.today()
    s = (label or "").strip()
    if re.search(r"(오전|오후)\s*\d{1,2}\s*:\s*\d{2}", s):
        return today
    if "어제" in s:
        return today - dt.timedelta(days=1)
    m = re.search(r"([월화수목금토일])요일", s)
    if m:
        delta = (today.weekday() - WEEK.index(m[1])) % 7 or 7
        return today - dt.timedelta(days=delta)
    m = re.search(r"(\d{4})\s*[.\-]\s*(\d{1,2})\s*[.\-]\s*(\d{1,2})", s)
    if m:
        try:
            return dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", s)
    if m:
        try:
            d = dt.date(today.year, int(m[1]), int(m[2]))
        except ValueError:
            return None
        return d if d <= today else d.replace(year=today.year - 1)
    return None


def activity(label, today=None, recent_days=30, quiet_days=182):
    """'recent'(30일 이내) / 'quiet'(6개월 이상 조용함) / 'mid'(그 사이) / 'unknown'."""
    today = today or dt.date.today()
    d = when_to_date(label, today)
    if d is None:
        return "unknown"
    days = (today - d).days
    if days <= recent_days:
        return "recent"
    if days >= quiet_days:
        return "quiet"
    return "mid"


def _dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def capture(hwnd):
    """창(컨트롤)을 이미지로. PrintWindow(PW_RENDERFULLCONTENT) 먼저, 안 되면 화면 영역 캡처. (이미지, 방식)"""
    import win32ui
    from PIL import Image, ImageGrab
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    w, h = r - l, b - t
    img, how = None, "printwindow"
    hdc = win32gui.GetWindowDC(hwnd)
    try:
        src = win32ui.CreateDCFromHandle(hdc)
        mem = src.CreateCompatibleDC()
        bmp = win32ui.CreateBitmap()
        bmp.CreateCompatibleBitmap(src, w, h)
        mem.SelectObject(bmp)
        ok = ctypes.windll.user32.PrintWindow(hwnd, mem.GetSafeHdc(), 2)
        if ok:
            info = bmp.GetInfo()
            img = Image.frombuffer("RGB", (info["bmWidth"], info["bmHeight"]),
                                   bmp.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        mem.DeleteDC()
        src.DeleteDC()
        win32gui.DeleteObject(bmp.GetHandle())
    finally:
        win32gui.ReleaseDC(hwnd, hdc)
    if img is None or len(set(img.convert("L").getextrema())) == 1:  # 실패 또는 단색(빈 그림)
        img, how = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True), "screen"
    return img, how


def ocr_words(img, lang="ko"):
    """이미지를 2배 확대해 ocr.ps1(Windows PowerShell 5.1 + WinRT OCR)로 읽는다. 좌표는 원래 크기 기준."""
    import json
    import subprocess
    from PIL import Image
    big = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    path = os.path.join(OUT, "_ocr_tmp.png")
    big.save(path)
    ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")
    p = subprocess.run([ps, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        os.path.join(BASE, "ocr.ps1"), "-Image", path, "-Lang", lang],
                       capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # 창 없는 앱에서 콘솔 창이 번쩍이지 않게
    try:
        os.remove(path)  # 대화 미리보기가 담긴 임시 그림은 남기지 않음
    except OSError:
        pass
    out = p.stdout.decode("utf-8", "replace").strip()
    if p.returncode != 0 or not out.startswith("["):
        raise RuntimeError("OCR 실패: " + p.stderr.decode("utf-8", "replace")[-300:])
    words = json.loads(out)
    for wd in words:
        for k in ("x", "y", "w", "h"):
            wd[k] = wd[k] / 2.0
    return words


def ocr_lines(words):
    """OCR 단어를 줄로. 같은 줄이라도 멀리 떨어진 덩어리(이름 … 시간)는 나눈다."""
    by = {}
    for wd in words:
        by.setdefault(wd["line"], []).append(wd)
    lines = []
    for ws in by.values():
        ws.sort(key=lambda a: a["x"])
        cur = [ws[0]]
        for a in ws[1:]:
            prev = cur[-1]
            if a["x"] - (prev["x"] + prev["w"]) > 2.0 * max(prev["h"], a["h"]):
                lines.append(cur)
                cur = [a]
            else:
                cur.append(a)
        lines.append(cur)
    res = []
    for ws in lines:
        x0 = min(a["x"] for a in ws)
        y0 = min(a["y"] for a in ws)
        x1 = max(a["x"] + a["w"] for a in ws)
        y1 = max(a["y"] + a["h"] for a in ws)
        res.append({"text": " ".join(a["text"] for a in ws), "x0": x0, "y0": y0, "x1": x1, "y1": y1})
    res.sort(key=lambda r: (r["y0"], r["x0"]))
    return res


def split_rows(lines, width, height=None):
    """줄을 방 칸으로. 줄 사이 세로 간격이 크게 벌어지는 곳을 칸 경계로 본다(시간 표시가 없어도 동작).
    칸의 첫 띠 = 이름(+오른쪽 시간), 그 아래 = 미리보기(+오른쪽 안 읽은 수)."""
    if not lines:
        return []
    xs = sorted(ln["x0"] for ln in lines)
    text_x = xs[len(xs) // 2]  # 글자 열의 시작(중앙값) - 프로필 사진 속 글자는 이보다 왼쪽
    right = max(width * 0.62, text_x + width * 0.25)
    body = [ln for ln in lines if ln["x0"] >= text_x - width * 0.06]
    body.sort(key=lambda ln: ln["y0"])
    hs = sorted(ln["y1"] - ln["y0"] for ln in body)
    lh = max(hs[len(hs) // 2], 8)
    # 세로 띠(같은 높이의 줄 묶음)
    bands = []
    for ln in body:
        if bands and ln["y0"] < bands[-1]["y1"] - 0.4 * lh:
            b = bands[-1]
            b["lines"].append(ln)
            b["y1"] = max(b["y1"], ln["y1"])
        else:
            bands.append({"y0": ln["y0"], "y1": ln["y1"], "lines": [ln]})
    gaps = [bands[i + 1]["y0"] - bands[i]["y1"] for i in range(len(bands) - 1)]
    small = sorted(gaps)[len(gaps) // 3] if gaps else 0
    cut = max(small * 2.2, lh * 0.9)
    groups, cur = [], [bands[0]]
    for i, g in enumerate(gaps):
        if g > cut:
            groups.append(cur)
            cur = [bands[i + 1]]
        else:
            cur.append(bands[i + 1])
    groups.append(cur)
    # 칸 높이는 일정하다: 앞 칸 시작에서 0.6칸도 안 내려와 시작한 묶음은 앞 칸의 꼬리(긴 미리보기 등)로 합친다
    if len(groups) >= 3:
        starts = [g[0]["y0"] for g in groups]
        diffs = sorted(starts[i + 1] - starts[i] for i in range(len(starts) - 1))
        pitch = diffs[len(diffs) * 2 // 3]
        merged = [groups[0]]
        for g in groups[1:]:
            if g[0]["y0"] - merged[-1][0]["y0"] < 0.6 * pitch:
                merged[-1] = merged[-1] + g
            else:
                merged.append(g)
        groups = merged
        # 칸은 일정한 간격으로 놓인다: 이름 줄은 같은 '위상'에 온다. 위상에서 벗어난 묶음은
        # 위로 잘린 칸의 미리보기나 두 줄 미리보기의 둘째 줄 → 앞 칸에 붙이거나(맨 위면) 버린다.
        if len(groups) >= 3:
            full = [g for g in groups if len(g) >= 2] or groups
            phases = sorted(g[0]["y0"] % pitch for g in full)
            ph = phases[len(phases) // 2]
            kept = []
            for g in groups:
                d = (g[0]["y0"] - ph) % pitch
                d = min(d, pitch - d)
                if d > 0.2 * pitch and len(g) == 1:
                    if kept:
                        kept[-1] = kept[-1] + g
                    continue
                kept.append(g)
            groups = kept
    rows = []
    for gi, grp in enumerate(groups):
        first = grp[0]["lines"]
        name_l = sorted([ln for ln in first if ln["x0"] < right], key=lambda ln: ln["x0"])
        right_l = [ln for ln in first if ln["x0"] >= right]
        if not name_l:
            continue
        # 화면 맨 위/아래에 걸쳐 잘린 칸은 버린다(앞뒤 화면에서 온전히 다시 읽힌다)
        if gi == 0 and grp[0]["y0"] < 0.8 * lh:
            continue
        if height and gi == len(groups) - 1 and grp[-1]["y1"] > height - 0.8 * lh:
            continue
        raw = " ".join(ln["text"] for ln in name_l).strip()
        when = ""
        for ln in right_l + name_l:
            m = WHEN_RE.search(ln["text"])
            if m:
                when = m[0]
                break
        if when:
            raw = raw.replace(when, "").strip()
        from .names import clean_name  # 아이콘·인원수·꼬리 기호 떼기
        name, members = clean_name(raw)
        if name.startswith("(광고)"):  # 채널 광고 메시지 미리보기가 이름 자리로 읽힌 것
            continue
        unread = ""
        preview = []
        for b in grp[1:]:
            for ln in sorted(b["lines"], key=lambda ln: ln["x0"]):
                mm = re.fullmatch(r"\s*(\d{1,3}\+?)\s*", ln["text"])
                if ln["x0"] >= right and mm:
                    unread = mm[1]
                elif ln["x0"] < right:
                    preview.append(ln["text"])
        rows.append({"name": name, "name_raw": raw, "members": members, "when": when,
                     "unread": unread, "preview": " ".join(preview).strip(), "y": round(grp[0]["y0"])})
    return rows


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def last_input():
    li = _LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(li)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
    return li.dwTime


def wheel(hwnd, notches):
    """목록 컨트롤에 마우스 휠 메시지(음수=아래로). 실제 마우스는 움직이지 않는다."""
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    lp = win32api.MAKELONG((l + r) // 2 & 0xFFFF, (t + b) // 2 & 0xFFFF)
    step = -120 if notches < 0 else 120
    for _ in range(abs(notches)):
        win32api.PostMessage(hwnd, win32con.WM_MOUSEWHEEL, win32api.MAKELONG(0, step & 0xFFFF), lp)
        time.sleep(0.03)


def scroll_top(lst):
    prev = None
    for _ in range(60):
        wheel(lst, 30)
        time.sleep(0.25)
        s = hashlib.md5(capture(lst)[0].tobytes()).hexdigest()
        if s == prev:
            break
        prev = s


def find_room_list(main):
    for c in children(main):
        if win32gui.GetClassName(c) == "EVA_VH_ListControl_Dblclk" and \
                win32gui.GetWindowText(c).startswith("ChatRoomListCtrl"):
            return c
    return 0


def cmd_rooms_ocr(limit=300, notches=5, force=False):
    import json
    _dpi_aware()
    main = find_main()
    if not main:
        log("실패: 카카오톡 창 없음")
        return 1
    if win32gui.IsIconic(main):
        log("실패: 카톡 창이 최소화돼 있습니다. 창을 띄워 두고 다시 실행해 주세요(다른 창에 가려지는 건 괜찮음).")
        return 1
    lst = find_room_list(main)
    if not lst or not win32gui.IsWindowVisible(lst):
        log("실패: 채팅 탭 방 목록(ChatRoomListCtrl)이 안 보입니다. 카톡에서 '채팅' 탭을 눌러 주세요.")
        return 1
    width = win32gui.GetWindowRect(lst)[2] - win32gui.GetWindowRect(lst)[0]
    scroll_top(lst)
    t0, start_in = time.time(), last_input()
    rooms, order, prev_sig, idle, pages, how_used, per_page = {}, [], None, 0, 0, set(), []
    stopped = ""
    while True:
        img, how = capture(lst)
        how_used.add(how)
        sig = hashlib.md5(img.tobytes()).hexdigest()
        if sig == prev_sig:
            break  # 더 내려가지 않음 = 끝
        prev_sig = sig
        if pages == 0:
            img.save(os.path.join(OUT, "ocr_page0.png"))
        rows = split_rows(ocr_lines(ocr_words(img)), width, img.height)
        per_page.append(len(rows))
        new = 0
        from .names import sim as _nsim
        for r in rows:
            # 화면이 겹친 부분에서 같은 방이 조금 다르게 읽힌 것(최근 12개와 매우 닮음)은 합친다
            if r["name"] and r["name"] not in rooms and \
                    any(_nsim(r["name"], o) >= 0.9 for o in order[-12:]):
                continue
            if r["name"] and r["name"] not in rooms:
                r["page"] = pages
                rooms[r["name"]] = r
                order.append(r["name"])
                new += 1
        pages += 1
        idle = idle + 1 if new == 0 else 0
        if len(order) >= limit:
            stopped = f"{limit}개 도달"
            break
        if idle >= 2:
            break
        if not force and last_input() != start_in:
            stopped = "사용자 입력 감지로 중단"
            break
        wheel(lst, -notches)
        time.sleep(0.7)
    elapsed = time.time() - t0
    if stopped != "사용자 입력 감지로 중단":
        scroll_top(lst)
    today = dt.date.today()
    data = []
    for n in order[:limit]:
        r = rooms[n]
        d = when_to_date(r["when"], today)
        r["date"] = d.isoformat() if d else None
        r["activity"] = activity(r["when"], today)
        data.append(r)
    with open(os.path.join(OUT, "rooms_ocr.json"), "w", encoding="utf-8") as f:
        json.dump({"collected": dt.datetime.now().isoformat(timespec="seconds"), "capture": sorted(how_used),
                   "pages": pages, "rows_per_page": per_page, "rooms": data}, f, ensure_ascii=False, indent=1)
    cnt = {k: sum(1 for r in data if r["activity"] == k) for k in ("recent", "mid", "quiet", "unknown")}
    log(f"캡처 방식: {sorted(how_used)}, 화면 {pages}장, 화면별 칸 수 {per_page}")
    log(f"방 {len(data)}개, {elapsed:.1f}초 {('(' + stopped + ')') if stopped else ''}")
    log(f"30일 이내 {cnt['recent']}, 30일~6개월 {cnt['mid']}, 6개월 이상 조용함 {cnt['quiet']}, 날짜 모름 {cnt['unknown']}")
    log("저장: output\\rooms_ocr.json")
    return 0


# ---------- 6) rooms-verify : OCR 이름으로 실제 방이 열리는지 (열면 바로 닫음, 내용 복사 안 함) ----------
def chat_windows():
    pid = win32process.GetWindowThreadProcessId(find_main())[1]
    res = {}

    def cb(w, _):
        if win32gui.IsWindowVisible(w) and win32process.GetWindowThreadProcessId(w)[1] == pid \
                and win32gui.FindWindowEx(w, None, "RICHEDIT50W", None):
            res[w] = win32gui.GetWindowText(w)
        return True

    win32gui.EnumWindows(cb, None)
    return res


def mismatch_kind(ocr, actual):
    if actual is None:
        return "창이 안 열림(검색 결과 없음)"
    if actual.startswith(ocr.rstrip(" .…")) and len(actual) > len(ocr.rstrip(" .…")):
        return "이름 뒷부분 잘림(창 폭)"
    if ocr.replace(" ", "") == actual.replace(" ", ""):
        return "띄어쓰기 차이"
    o = ocr.rstrip(" .…")
    if (ocr.endswith("...") or ocr.endswith("…")) and actual.startswith(o):
        return "말줄임"
    if re.fullmatch(re.escape(actual) + r"\s*\d+", ocr):
        return "인원수가 이름에 붙음"
    plain = "".join(ch for ch in actual if ord(ch) < 0x2100 or 0xAC00 <= ord(ch) <= 0xD7A3 or 0x3130 <= ord(ch) <= 0x318F)
    if ocr.replace(" ", "") == plain.replace(" ", ""):
        return "이모지·특수문자 누락"
    return "글자 오인식"


def search_query(name, n=6):
    """OCR 이름에서 검색어(앞부분)를 만든다: 앞쪽 기호를 떼고 앞 n글자."""
    s = re.sub(r"^[^\w가-힣\[(]+", "", name).strip()
    return s[:n].strip()


def similar(a, b):
    import difflib
    na, nb = re.sub(r"\s+", "", a).lower(), re.sub(r"\s+", "", b).lower()
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def open_by_query(query, wait=4.0):
    raise RuntimeError("pocbase.open_by_query 사용 금지 - kakao.open_by_query_safe 사용")


def _old_open_by_query_unused(query, wait=4.0):
    main = find_main()
    before = chat_windows()
    for edit in [e for e in find_search_edits(main) if win32gui.IsWindowVisible(e)]:
        win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, query)
        time.sleep(1.0)
        post_key(edit, win32con.VK_RETURN)
        t0 = time.time()
        while time.time() - t0 < wait:
            time.sleep(0.3)
            now = chat_windows()
            new = [w for w in now if w not in before]
            if new:
                win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, "")
                return new[0], now[new[0]], True
        fg = win32gui.GetForegroundWindow()
        win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, "")
        if fg in before:
            return fg, before[fg], False
    return 0, None, False


def verify_name(name):
    """OCR 이름 → 실제 창 제목. 먼저 이름 그대로, 안 되면 앞 몇 글자로 검색해 비슷하면 그 제목을 채택."""
    try:
        hw, opened = open_room(name)
        if opened:
            time.sleep(0.4)
            win32api.PostMessage(hw, win32con.WM_CLOSE, 0, 0)
        return name, "exact", None
    except RuntimeError:
        pass
    # open_room이 엉뚱한 방을 열었을 수 있으니 정리
    first_actual = None
    for q in (search_query(name, 6), search_query(name, 3)):
        if not q:
            continue
        hw, title, opened = open_by_query(q)
        if hw and opened:
            time.sleep(0.4)
            win32api.PostMessage(hw, win32con.WM_CLOSE, 0, 0)
        if title and first_actual is None:
            first_actual = title
        if title and similar(name, title) >= 0.6 and len(title) >= 0.6 * len(name):
            return title, "prefix", None
        time.sleep(0.5)
    return None, "fail", first_actual


def cmd_rooms_verify(n=5, fix=False):
    import json
    with open(os.path.join(OUT, "rooms_ocr.json"), encoding="utf-8") as f:
        data = json.load(f)
    names = [r["name"] for r in data["rooms"]][:n]
    if fix:
        ok, kinds, detail = 0, {}, []
        for i, name in enumerate(names):
            before = chat_windows()
            got, how, actual = verify_name(name)
            for w in chat_windows():  # 이번에 새로 열린 창은 모두 닫는다
                if w not in before:
                    win32api.PostMessage(w, win32con.WM_CLOSE, 0, 0)
            if got:
                ok += 1
                data["rooms"][i]["name_verified"] = got
                detail.append({"ocr": name, "result": how, "verified": got})
            else:
                k = mismatch_kind(name, actual)
                kinds[k] = kinds.get(k, 0) + 1
                detail.append({"ocr": name, "result": "fail", "actual": actual, "kind": k})
            time.sleep(0.8)
        with open(os.path.join(OUT, "rooms_ocr.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        with open(os.path.join(OUT, "rooms_verify.json"), "w", encoding="utf-8") as f:
            json.dump(detail, f, ensure_ascii=False, indent=1)
        ex = sum(1 for d in detail if d["result"] == "exact")
        log(f"[보완] 위쪽 {len(names)}개 중 {ok}개 확인(이름 그대로 {ex}, 앞글자 검색 {ok - ex}). 실패 유형: {kinds or '없음'}")
        log("name_verified 저장: output\\rooms_ocr.json")
        return 0
    ok, kinds, detail = 0, {}, []
    for name in names:
        before = chat_windows()
        try:
            hw, opened = open_room(name)
            ok += 1
            if opened:
                time.sleep(0.5)
                win32api.PostMessage(hw, win32con.WM_CLOSE, 0, 0)
            detail.append({"ocr": name, "result": "ok"})
        except RuntimeError:
            time.sleep(0.5)
            extra = {w: t for w, t in chat_windows().items() if w not in before}
            actual = next(iter(extra.values()), None)
            if actual is None:  # 이미 열려 있던 창이 앞으로 나온 경우
                fg = win32gui.GetForegroundWindow()
                actual = before.get(fg)
            for w in extra:
                win32api.PostMessage(w, win32con.WM_CLOSE, 0, 0)
            k = mismatch_kind(name, actual)
            kinds[k] = kinds.get(k, 0) + 1
            detail.append({"ocr": name, "result": "fail", "actual": actual, "kind": k})
        time.sleep(0.8)
    with open(os.path.join(OUT, "rooms_verify.json"), "w", encoding="utf-8") as f:
        json.dump(detail, f, ensure_ascii=False, indent=1)
    log(f"위쪽 {len(names)}개 중 {ok}개 정확히 열림. 실패 유형: {kinds or '없음'}")
    log("자세한 결과: output\\rooms_verify.json")
    return 0


# ---------- 7) 직접 등록 ----------
MANUAL = os.path.join(OUT, "rooms_manual.json")


def manual_load():
    import json
    try:
        with open(MANUAL, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return []


def cmd_rooms_manual(action, name=None):
    import json
    rooms = manual_load()
    if action == "add" and name:
        if name not in rooms:
            rooms.append(name)
        log(f"등록: 총 {len(rooms)}개")
    elif action == "remove" and name:
        if name in rooms:
            rooms.remove(name)
            log(f"삭제: 총 {len(rooms)}개")
        else:
            log("목록에 없는 이름입니다.")
    elif action == "list":
        for r in rooms:
            log(r)
        log(f"(총 {len(rooms)}개)")
        return 0
    else:
        log('사용: rooms add "이름" / rooms remove "이름" / rooms list')
        return 1
    with open(MANUAL, "w", encoding="utf-8") as f:
        json.dump(rooms, f, ensure_ascii=False, indent=1)
    return 0


# ---------- 4) draft (전송하지 않음) ----------
def cmd_draft(room, text):
    hw, _ = open_room(room)
    if win32gui.GetWindowText(hw) != room:
        log("중단: 열린 방 이름이 다릅니다.")
        return 1
    edit = win32gui.FindWindowEx(hw, None, "RICHEDIT50W", None)
    if not edit:
        log("실패: 입력창을 찾지 못했습니다.")
        return 1
    win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, text)
    log(f"성공: '{room}' 입력창에 초안을 띄웠습니다. 엔터는 누르지 않았습니다.")
    return 0


def main(argv):
    if len(argv) < 2:
        log(__doc__)
        return 0
    c = argv[1]
    try:
        if c == "check":
            return cmd_check()
        if c == "rooms" and len(argv) >= 3:
            return cmd_rooms_manual(argv[2], argv[3] if len(argv) >= 4 else None)
        if c == "rooms":
            return cmd_rooms()
        if c == "rooms-ocr":
            return cmd_rooms_ocr(force="--force" in argv)
        if c == "rooms-verify":
            nums = [a for a in argv[2:] if a.isdigit()]
            return cmd_rooms_verify(int(nums[0]) if nums else 5, fix="--fix" in argv)
        if c == "read" and len(argv) >= 3:
            return cmd_read(argv[2])
        if c == "draft" and len(argv) >= 4:
            return cmd_draft(argv[2], argv[3])
        if c == "parse-test":
            return parse_test()
    except Exception as e:
        log("오류:", e)
        return 1
    log(__doc__)
    return 0


def parse_test():
    sample = ("2026년 12월 6일 일요일\n[김철수] [오후 3:04] 안녕하세요\n두 번째 줄\n"
              "[나] [오전 12:10] 네\n")
    r = parse(sample)
    assert len(r) == 2 and r[0]["at"] == "2026-12-06T15:04" and r[1]["at"] == "2026-12-06T00:10", r
    assert r[0]["text"] == "안녕하세요\n두 번째 줄"
    # 카톡 복사 형식: 메시지 사이 빈 줄 + 여러 줄 메시지 안의 빈 줄
    sample2 = ("2026년 12월 5일 토요일\n\n[가] [오후 4:39] 첫 줄\n\n셋째 줄\n\n"
               "[가] [오후 4:40] 다음\n\n2026년 12월 6일 일요일\n\n[가] [오전 9:01] 끝\n")
    r = parse(sample2)
    assert [m["text"] for m in r] == ["첫 줄\n\n셋째 줄", "다음", "끝"], r
    assert r[2]["at"] == "2026-12-06T09:01", r
    # 시간 표시 분류
    td = dt.date(2026, 12, 6)
    assert when_to_date("오후 3:04", td) == td
    assert when_to_date("어제", td) == dt.date(2026, 12, 5)
    assert when_to_date("12월 3일", td) == dt.date(2026, 12, 3)
    assert when_to_date("2025. 11. 2.", td) == dt.date(2025, 11, 2)
    assert when_to_date("월요일", td) == dt.date(2026, 11, 30)
    assert activity("어제", td) == "recent" and activity("2025. 11. 2.", td) == "quiet"
    assert activity("9월 1일", td) == "mid"
    log("parse-test 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
