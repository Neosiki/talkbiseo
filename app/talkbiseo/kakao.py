# -*- coding: utf-8 -*-
"""카톡 PC 조작(안전판). 메시지 전송(엔터)은 절대 하지 않는다.
입력창 입력은 3단계 put_draft 하나뿐: 사용자가 PC에서 버튼을 눌렀을 때, 비어 있는 입력창에 초안만 넣는다.

안전 규칙
 (a) 글자는 '메인 창 채팅 탭 검색창'으로 확인된 Edit에만 넣는다:
     ChatRoomListCtrl과 같은 부모 아래에 있고, 화면에 보이는 Edit.
 (b) 작업 전·엔터 전에 카톡의 다른 팝업 창(메인·채팅방·광고 띠가 아닌 보이는 창)이 있으면 멈춘다.
 (c) 입력 뒤에는 항상 검색칸을 비운다.
"""
import time

import win32api
import win32con
import win32gui
import win32process

from . import config  # noqa: F401  (TALKBISEO_DATA 설정)
from . import names
from . import pocbase as pb


class Unsafe(Exception):
    """안전 조건이 맞지 않아 멈춤."""


def main_window():
    return pb.find_main()


def kakao_pid(main=None):
    main = main or main_window()
    return win32process.GetWindowThreadProcessId(main)[1] if main else 0


def _child_classes(h):
    out = set()

    def cb(c, _):
        out.add(win32gui.GetClassName(c))
        return True

    try:
        win32gui.EnumChildWindows(h, cb, None)
    except Exception:
        pass
    return out


def is_chat_window(h):
    return bool(win32gui.FindWindowEx(h, None, "RICHEDIT50W", None)) and \
        bool(win32gui.FindWindowEx(h, None, "EVA_VH_ListControl_Dblclk", None))


def chat_windows(main=None):
    """보이는 채팅방 창 {hwnd: 제목}."""
    main = main or main_window()
    pid = kakao_pid(main)
    res = {}

    def cb(w, _):
        if w != main and win32gui.IsWindowVisible(w) and win32process.GetWindowThreadProcessId(w)[1] == pid \
                and is_chat_window(w):
            res[w] = win32gui.GetWindowText(w)
        return True

    if pid:
        win32gui.EnumWindows(cb, None)
    return res


WS_EX_NOACTIVATE = 0x08000000
INPUT_CLASSES = ("Edit", "RICHEDIT50W", "RichEdit20W", "RichEdit20A")


def _owner_chain(w, limit=6):
    out, o = [], w
    for _ in range(limit):
        o = win32gui.GetWindow(o, win32con.GW_OWNER)
        if not o:
            break
        out.append(o)
    return out


def is_dangerous(kids, exstyle, title, room_owned, main_owned):
    """창 하나가 위험한가. kids=하위 컨트롤 클래스 집합."""
    has_input = any(c in kids for c in INPUT_CLASSES)
    if not has_input:
        # 입력칸이 없어도, 채팅방·메인 창에 딸리지 않은 '제목 있는 대화상자'는 조심스럽게 위험으로 본다
        return bool(title and kids and not room_owned and not main_owned)
    if exstyle & WS_EX_NOACTIVATE:
        return False  # 새 메시지 알림(토스트): 포커스를 받지 않아 입력이 들어갈 수 없음
    return True


def popup_scan(main=None):
    """위험한 카톡 창 목록 [{'desc':…, 'room': 그 창을 띄운 채팅방 창(없으면 0)}].

    위험 = 입력칸(Edit/RICHEDIT)이 있고 포커스를 받는 독립 창(친구 추가 등), 또는 확인 창(모달).
    통과 = 입력칸 없는 창(채널 바로가기 목록, 광고 띠·카드, 그림자), 포커스를 받지 않는 알림 창(토스트).
    """
    main = main or main_window()
    pid = kakao_pid(main)
    chats = chat_windows(main) if main else {}
    res = []

    def cb(w, _):
        if w == main or w in chats or not win32gui.IsWindowVisible(w) \
                or win32process.GetWindowThreadProcessId(w)[1] != pid:
            return True
        l, t, r, b = win32gui.GetWindowRect(w)
        if r - l <= 1 or b - t <= 1:
            return True
        cls = win32gui.GetClassName(w)
        if cls == "KakaoTalkShadowWndClass":
            return True
        kids = _child_classes(w)
        ex = win32gui.GetWindowLong(w, win32con.GWL_EXSTYLE)
        chain = _owner_chain(w)
        room = next((o for o in chain if o in chats), 0)
        title = win32gui.GetWindowText(w)
        if not is_dangerous(kids, ex, title, bool(room), main in chain):
            return True
        res.append({"hwnd": w, "room": room,
                    "desc": (cls, len(title), (r - l, b - t), (l, t), sorted(kids)[:4], hex(ex),
                             "채팅방 소속" if room else ("메인 소속" if main in chain else "독립"))})
        return True

    if pid:
        win32gui.EnumWindows(cb, None)
    # 확인 창(모달)이 떠 있으면 메인·채팅방 창이 '사용 불가' 상태가 된다
    for w in [main] + list(chats):
        if w and not win32gui.IsWindowEnabled(w):
            res.append({"hwnd": 0, "room": w if w != main else 0,
                        "desc": ("모달 창 열림", 0, (0, 0), "채팅방" if w != main else "메인")})
    return res


def popups(main=None):
    """위험한 창 설명 목록(없으면 빈 목록)."""
    return [p["desc"] for p in popup_scan(main)]

def wait_popup_scan(main=None, timeout=8.0):
    """잠깐 떴다 사라지는 창은 기다린다(그동안 아무것도 입력하지 않음). 남아 있는 위험 창 목록(popup_scan 형식)."""
    t0 = time.time()
    p = popup_scan(main)
    while p and time.time() - t0 < timeout:
        time.sleep(0.5)
        p = popup_scan(main)
    if p:
        save_popup_images([x["hwnd"] for x in p if x["hwnd"]])
    return p


def wait_no_popups(main=None, timeout=8.0):
    return [x["desc"] for x in wait_popup_scan(main, timeout)]


def save_popup_images(hwnds):
    """멈춘 원인이 된 창을 그림으로 남긴다(PC data 폴더에만). 원인 파악용."""
    import os
    from . import config
    try:
        for i, w in enumerate(hwnds[:3]):
            img, _ = pb.capture(w)
            img.save(os.path.join(config.DATA, f"popup_last_{i}.png"))
    except Exception:
        pass

def chat_search_edit(main=None):
    """채팅 탭 검색창: ChatRoomListCtrl과 같은 부모 아래의 '보이는' Edit. 못 찾으면 0.
    (검색어가 들어가면 카톡이 같은 부모 안에서 방 목록을 숨기고 검색 결과 목록을 보여 준다)"""
    main = main or main_window()
    if not main:
        return 0
    lst = pb.find_room_list(main)
    if not lst or not win32gui.IsWindowVisible(win32gui.GetParent(lst)):
        return 0
    parent = win32gui.GetParent(lst)
    e = win32gui.FindWindowEx(parent, None, "Edit", None)
    while e:
        if win32gui.GetParent(e) == parent and win32gui.IsWindowVisible(e):
            return e
        e = win32gui.FindWindowEx(parent, e, "Edit", None)
    return 0


def check_ready():
    """작업 전 점검. 문제가 있으면 Unsafe(이유)."""
    main = main_window()
    if not main:
        raise Unsafe("카카오톡 창 없음(카톡 실행·로그인 필요)")
    if win32gui.IsIconic(main):
        raise Unsafe("카톡 창이 최소화됨")
    lst = pb.find_room_list(main)
    # 검색칸을 비운 직후에는 카톡이 방 목록을 다시 보여 주기까지 잠깐 걸린다
    for _ in range(15):
        if lst and win32gui.IsWindowVisible(lst):
            break
        time.sleep(0.2)
        lst = pb.find_room_list(main)
    if not lst or not win32gui.IsWindowVisible(lst):
        raise Unsafe("채팅 탭이 열려 있지 않음")
    p = wait_no_popups(main)
    if p:
        raise Unsafe(f"카톡에 다른 창이 떠 있음 {p}")
    if not chat_search_edit(main):
        raise Unsafe("채팅 탭 검색창을 확인하지 못함")
    return main


def _search_type(query):
    """확인된 검색창에 query를 넣는다(엔터 없음). (main, 검색창). 호출 쪽에서 반드시 clear_search."""
    main = check_ready()
    edit = chat_search_edit(main)
    win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, query)
    time.sleep(1.2)
    # 입력 직후 재확인: 그 사이 위험한 창이 떴거나 검색창이 바뀌었으면 비우고 멈춤
    if wait_no_popups(main) or chat_search_edit(main) != edit:
        clear_search(edit)
        raise Unsafe("입력 중 다른 창이 떠서 멈춤")
    return main, edit


def _search_enter(query):
    """검색 결과 첫 방 열기(엔터는 검색창에만 보낸다). 검색창 hwnd 반환. 호출 쪽에서 반드시 clear_search."""
    main, edit = _search_type(query)
    pb.post_key(edit, win32con.VK_RETURN)
    return edit


def clear_search(edit=None):
    edit = edit or chat_search_edit()
    if edit and win32gui.IsWindow(edit):
        win32api.SendMessage(edit, win32con.WM_SETTEXT, 0, "")


def close_window(hw):
    if hw and win32gui.IsWindow(hw):
        win32api.PostMessage(hw, win32con.WM_CLOSE, 0, 0)


def _wait_new_or_front(before, title=None, wait=4.0):
    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(0.3)
        now = chat_windows()
        for w, t in now.items():
            if title is not None and t == title:
                return w, t, w not in before
            if title is None and w not in before:
                return w, t, True
    if title is None:
        fg = win32gui.GetForegroundWindow()
        if fg in before:
            return fg, before[fg], False
    return 0, None, False


def _close_new(before):
    for w in chat_windows():
        if w not in before:
            close_window(w)


def open_room_safe(name, wait=4.0):
    """제목이 정확히 name인 방을 연다(검색 결과 첫 방). (hwnd, 새로열림) / 실패 (0, False). 잘못 열린 창은 닫는다."""
    before = chat_windows()
    for w, t in before.items():
        if t == name:
            return w, False
    edit = _search_enter(name)
    try:
        hw, _, new = _wait_new_or_front(before, title=name, wait=wait)
    finally:
        clear_search(edit)
    if not hw:
        _close_new(before)
    return hw, new


# ---------- 검색 결과 목록 OCR로 고르기 ----------
def search_list(main=None):
    """검색어가 들어간 뒤 보이는 검색 결과 목록(SearchListCtrl). 방 목록과 같은 부모 아래."""
    main = main or main_window()
    lst = pb.find_room_list(main)
    if not lst:
        return 0
    parent = win32gui.GetParent(lst)
    for c in pb.children(main):
        if win32gui.GetClassName(c) == "EVA_VH_ListControl_Dblclk" and win32gui.GetParent(c) == parent \
                and win32gui.IsWindowVisible(c) and win32gui.GetWindowText(c).startswith("SearchListCtrl"):
            return c
    return 0


def _dpi_scale(hw):
    """이 프로그램이 보는 화면 좌표 → 카톡 창 안 좌표 배율(카톡은 고DPI 화면에서 확대돼 그려짐)."""
    import ctypes
    try:
        u = ctypes.windll.user32
        wd = u.GetDpiForWindow(hw)
        mon = u.MonitorFromWindow(hw, 2)
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        ctypes.windll.shcore.GetDpiForMonitor(mon, 0, ctypes.byref(dx), ctypes.byref(dy))
        if wd and dx.value:
            return dx.value / wd
    except Exception:
        pass
    return 1.0


def _dblclick(hw, x, y):
    """목록 컨트롤에 두 번 누르기 메시지(실제 마우스는 움직이지 않음)."""
    lp = win32api.MAKELONG(int(x) & 0xFFFF, int(y) & 0xFFFF)
    win32api.PostMessage(hw, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lp)
    win32api.PostMessage(hw, win32con.WM_LBUTTONUP, 0, lp)
    win32api.PostMessage(hw, win32con.WM_LBUTTONDBLCLK, win32con.MK_LBUTTON, lp)
    win32api.PostMessage(hw, win32con.WM_LBUTTONUP, 0, lp)


def search_rows(main):
    """지금 보이는 검색 결과를 OCR. (목록 hwnd, 칸들[{name,y}], 그림 폭) / OCR 실패면 rows=None."""
    sl = search_list(main)
    if not sl:
        return 0, None, 0
    img, _ = pb.capture(sl)
    try:
        rows = pb.split_rows(pb.ocr_lines(pb.ocr_words(img)), img.width, img.height)
    except Exception:
        return sl, None, img.width
    return sl, rows, img.width


def open_best_result(query, cands, wait=4.0):
    """query로 검색 → 결과 목록 OCR → cands(이름 후보)와 가장 닮은 칸을 열고 제목을 확인.
    (hwnd, 제목, 새로열림, 점수, 사유). 실패면 hwnd=0. OCR이 안 되면 사유 'ocr'."""
    before = chat_windows()
    main, edit = _search_type(query)
    try:
        sl, rows, width = search_rows(main)
        if rows is None:
            return 0, None, False, 0.0, "ocr"
        if not rows:
            return 0, None, False, 0.0, "결과 없음"
        scored = sorted(((max(names.head_sim(c, r["name"]) for c in cands), i) for i, r in enumerate(rows)), reverse=True)
        best, bi = scored[0]
        if best < 0.6:
            return 0, rows[0]["name"], False, best, "비슷한 방 없음"
        # 누르기 직전 재확인
        if wait_no_popups(main) or search_list(main) != sl:
            raise Unsafe("결과를 고르는 중 다른 창이 떠서 멈춤")
        k = _dpi_scale(sl)
        _dblclick(sl, width * 0.4 * k, (rows[bi]["y"] + 10) * k)
        hw, title, new = _wait_new_or_front(before, title=None, wait=wait)
    finally:
        clear_search(edit)
    if hw and title and any(names.good_match(c, title) for c in cands):
        return hw, title, new, best, "ok"
    if hw and new:
        close_window(hw)
    _close_new(before)
    return 0, title, False, best, "열린 방 이름 다름" if title else "창이 안 열림"


def open_by_query_safe(query, wait=4.0):
    """앞글자 검색으로 첫 결과 방 열기(엔터). (hwnd, 제목, 새로열림). OCR이 안 될 때만 쓰는 예비 방법."""
    before = chat_windows()
    edit = _search_enter(query)
    try:
        return _wait_new_or_front(before, title=None, wait=wait)
    finally:
        clear_search(edit)


def alt_names(name):
    """OCR 흔한 오류 보정 후보: 이름 앞 방 종류 아이콘(말풍선)이 0·O·( 로 읽힘, 'AI'가 '시'로 읽힘."""
    import re
    out = []
    s = re.sub(r"^[0Oo(○◎●]\s*", "", name)
    if s != name and s:
        out.append(s)
    for x in [name] + out:
        if x.startswith("시"):
            out.append("AI" + x[1:])
        m = re.match(r"^[(\[]\s*시(.*)$", x)
        if m:
            out.append(x[0] + "AI" + m[1])
    seen, res = set(), []
    for x in out:
        x = x.strip()
        if x and x != name and x not in seen:
            seen.add(x)
            res.append(x)
    return res


def _queries(name, alts):
    """검색어 후보: 전체 이름 → 앞 6글자 → 가운데 5글자(앞글자 오인식 대비) → 앞 3글자."""
    import re
    qs = []
    for x in [name] + alts[:1]:
        s = re.sub(r"^[^\w가-힣\[(]+", "", x).strip()
        s = re.sub(r"(\.\.\.|…)+$", "", s).strip()
        core = re.sub(r"[^\w가-힣]+", "", s)
        for q in (s if len(s) <= 24 else "", pb.search_query(s, 6), core[2:7] if len(core) >= 8 else "",
                  pb.search_query(s, 3), core[:2] if len(core) <= 6 else ""):
            q = (q or "").strip()
            if len(q) >= 2 and q not in qs:
                qs.append(q)
    return qs


def resolve_and_open(name, max_queries=5):
    """이름(OCR일 수 있음)으로 방 열기. 이미 열린 창 → 검색 결과 목록 OCR로 가장 닮은 방 고르기.
    성공: (hwnd, 실제제목, 새로열림, 방법) / 실패: (0, 마지막으로 본 제목 or None, False, 실패유형)."""
    alts = alt_names(name)
    cands = [name] + alts
    for w, t in chat_windows().items():
        if t == name or any(names.good_match(c, t) for c in cands):
            return w, t, False, "이미 열림"
    last_title, why = None, "결과 없음"
    for q in _queries(name, alts)[:max_queries]:
        hw, title, new, score, why_q = open_best_result(q, cands)
        if why_q == "ocr":  # 결과 목록을 못 읽으면 예전 방식(첫 결과 열고 제목 확인)
            before = chat_windows()
            hw, title, new = open_by_query_safe(q)
            if hw and title and any(names.good_match(c, title) for c in cands):
                return hw, title, new, "first"
            if hw and new:
                close_window(hw)
            _close_new(before)
            why_q = "열린 방 이름 다름" if title else "창이 안 열림"
        elif hw:
            return hw, title, new, "search"
        last_title = title or last_title
        if why_q != "결과 없음" or why == "결과 없음":
            why = why_q
        time.sleep(0.3)
    return 0, last_title, False, {"결과 없음": "창이 안 열림(검색 결과 없음)", "비슷한 방 없음": "비슷한 방 없음",
                                  "열린 방 이름 다름": "글자 오인식", "창이 안 열림": "창이 안 열림"}.get(why, why)

def copy_room_text(hw, history_pages=3):
    """채팅방 창의 대화 영역을 Ctrl+A, Ctrl+C로 복사(클립보드는 원래대로 되돌림).
    카톡은 화면에 불러온 대화만 복사되므로, 먼저 위로 몇 번 굴려 이전 대화를 더 불러온다."""
    lst = win32gui.FindWindowEx(hw, None, "EVA_VH_ListControl_Dblclk", None)
    if not lst:
        return ""
    for _ in range(history_pages):
        pb.wheel(lst, 15)
        time.sleep(0.6)
    for attempt in range(2):
        text = _copy_once(lst)
        if text:
            return text
        time.sleep(1.5)  # 방이 막 열려 대화를 아직 불러오는 중일 수 있음
    return ""


def _copy_once(lst):
    before = pb.clip_get()
    pb.clip_set("")
    time.sleep(0.3)
    pb.post_key(lst, ord("A"), [win32con.VK_CONTROL])
    time.sleep(0.8)
    pb.post_key(lst, ord("C"), [win32con.VK_CONTROL])
    text = ""
    for _ in range(12):
        time.sleep(0.3)
        text = pb.clip_get()
        if text:
            break
    pb.clip_set(before)
    return text


# ---------- 3단계: 휴대폰에서 온 초안을 입력창에 넣기(엔터 없음) ----------
def chat_input(hw):
    """채팅방 창의 입력창(RICHEDIT50W). 없으면 0."""
    inp = win32gui.FindWindowEx(hw, None, "RICHEDIT50W", None)
    return inp if inp and win32gui.IsWindowVisible(inp) and win32gui.IsWindowEnabled(inp) else 0


# 카톡 입력창은 비어 있을 때 안내 글자('메시지 입력')를 글로 갖고 있다
INPUT_PLACEHOLDERS = ("메시지 입력", "메시지를 입력하세요", "메시지를 입력해 주세요")


def read_input(inp):
    import ctypes
    n = win32api.SendMessage(inp, win32con.WM_GETTEXTLENGTH, 0, 0)
    buf = ctypes.create_unicode_buffer(n + 2)
    ctypes.windll.user32.SendMessageW(inp, win32con.WM_GETTEXT, n + 2, buf)
    return buf.value


def input_is_empty(inp):
    t = read_input(inp).strip()
    return t == "" or t in INPUT_PLACEHOLDERS


def _idle_seconds():
    import ctypes

    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LII()
    li.cbSize = ctypes.sizeof(li)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
    return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000


def _focus(hw, inp):
    """방 창을 맨 앞으로, 입력창에 포커스. 맨 앞이 됐으면 True."""
    import ctypes
    import win32process
    u = ctypes.windll.user32
    fg = win32gui.GetForegroundWindow()
    me = win32api.GetCurrentThreadId()
    tw = win32process.GetWindowThreadProcessId(hw)[0]
    tf = win32process.GetWindowThreadProcessId(fg)[0] if fg else me
    u.AttachThreadInput(me, tw, True)
    u.AttachThreadInput(tf, tw, True)
    try:
        if win32gui.IsIconic(hw):
            win32gui.ShowWindow(hw, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hw)
        win32gui.SetFocus(inp)
    except Exception:
        pass
    finally:
        u.AttachThreadInput(me, tw, False)
        u.AttachThreadInput(tf, tw, False)
    time.sleep(0.3)
    return win32gui.GetForegroundWindow() == hw


def _paste(hw, inp):
    """맨 앞 방 창의 입력창에 Ctrl+V(사람이 붙여넣는 것과 같음). 엔터는 보내지 않는다."""
    for vk in (win32con.VK_SHIFT, win32con.VK_MENU):  # 다른 조합키가 눌린 상태면 하지 않음
        if win32api.GetAsyncKeyState(vk) & 0x8000:
            return False
    if not _focus(hw, inp):
        return False
    win32api.keybd_event(win32con.VK_CONTROL, 0, 0, 0)
    win32api.keybd_event(ord("V"), 0, 0, 0)
    win32api.keybd_event(ord("V"), 0, win32con.KEYEVENTF_KEYUP, 0)
    win32api.keybd_event(win32con.VK_CONTROL, 0, win32con.KEYEVENTF_KEYUP, 0)
    time.sleep(0.8)
    return True


def fill_input(inp, text, hw=None):
    """입력창이 비어 있을 때만(안내 글자만 있을 때 포함) 클립보드 붙여넣기로 text를 넣는다.
    카톡이 '입력됨'으로 알아채도록 실제 붙여넣기를 쓰고(WM_SETTEXT는 쓰지 않음), 원래 클립보드는 되돌린다.
    엔터는 보내지 않는다. PC를 쓰는 중이면 기다렸다가, 계속 쓰면 멈춘다. (ok, 메시지)."""
    if not inp or not win32gui.IsWindow(inp):
        return False, "입력창을 찾지 못함"
    hw = hw or win32gui.GetParent(inp)
    if not input_is_empty(inp):
        return False, "입력창에 쓰던 글이 있어 넣지 않음"
    t0 = time.time()
    while _idle_seconds() < 1.5:  # 버튼을 누른 손이 마우스·키보드에서 떨어질 때까지
        if time.time() - t0 > 15:
            return False, "PC를 쓰고 계셔서 멈춤(잠시 손을 떼고 다시 눌러 주세요)"
        time.sleep(0.3)
    saved, _bad = pb.clip_snapshot()  # 글자·사진·파일 목록 등 원래 클립보드 전체
    try:
        pb.clip_set(text)
        win32api.SendMessage(inp, win32con.EM_SETSEL, 0, -1)  # 비어 있음(안내 글자뿐)을 확인했으니 통째로 바꿔 넣기
        ok = _paste(hw, inp)
    finally:
        if saved:
            pb.clip_restore(saved)
        else:
            pb.clip_set("")
    if not ok:
        return False, "방 창을 앞으로 가져오지 못해 멈춤"
    flat = lambda x: x.replace("\r", "").replace("\n", "")  # noqa: E731  (입력창은 줄바꿈을 \r로 바꿈)
    if flat(read_input(inp)) != flat(text):
        return False, "입력창에 글이 들어가지 않음(확인해 주세요)"
    return True, "입력창에 초안을 넣었습니다(보내기는 직접 엔터)"


def put_draft(room, text):
    """room(정확한 창 제목) 방을 안전하게 열고, 위험 창이 없고 입력창이 비었을 때만 초안을 넣는다. (ok, 메시지).
    엔터는 누르지 않는다. 연 방은 사용자가 보도록 그대로 둔다(실패하면 새로 연 창만 닫음)."""
    try:
        main = check_ready()
    except Unsafe as e:
        return False, f"멈춤: {e}"
    hw, new = open_room_safe(room)
    if not hw:
        return False, "방을 열지 못함(검색 결과에 정확히 같은 이름 없음)"
    def bail(msg):
        if new:
            close_window(hw)
        return False, msg
    if win32gui.GetWindowText(hw) != room:
        return bail("열린 방 이름이 다름")
    time.sleep(0.5)
    p = popups(main)
    if p:
        return bail(f"멈춤: 카톡에 다른 창이 떠 있음 {p}")
    inp = chat_input(hw)
    ok, msg = fill_input(inp, text, hw)
    if not ok:
        return bail(msg) if "쓰던 글" not in msg else (False, msg)
    return True, msg
