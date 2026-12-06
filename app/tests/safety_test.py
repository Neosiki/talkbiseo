# -*- coding: utf-8 -*-
"""안전 시험: 검색창 확인 / 위험 창 판정 / 위험 창이 있으면 아무것도 입력하지 않음 / 입력은 검색창에만.
방 이름·내용은 출력하지 않음."""
import ctypes
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402

from talkbiseo import kakao, pocbase as pb  # noqa: E402

ctypes.windll.shcore.SetProcessDpiAwareness(2)
NOROOM = "톡비서안전시험없는방"
results = []


def check(label, ok, extra=""):
    results.append(ok)
    print(("통과 " if ok else "실패 ") + label, extra)


main = kakao.main_window()
lst = pb.find_room_list(main)
edit = kakao.chat_search_edit(main)
check("1) 검색창 확인(방 목록과 같은 부모·보임)", bool(edit) and win32gui.GetParent(edit) == win32gui.GetParent(lst)
      and bool(win32gui.IsWindowVisible(edit)))
others = [c for c in pb.children(main) if win32gui.GetClassName(c) == "Edit" and c != edit]
print("   그 밖의 Edit", len(others), "개는 입력 대상에서 제외 | 지금 위험 창:", kakao.popups(main))

# 2) 창 판정 규칙
NA = kakao.WS_EX_NOACTIVATE
cases = [
    ("새 메시지 알림(토스트: RICHEDIT, 포커스 안 받음)", ({"RICHEDIT50W"}, NA | 0x80088, "", False, False), False),
    ("채널 바로가기 목록(입력칸 없음)", ({"EVA_VH_ListControl_Dblclk", "_EVA_CustomScrollCtrl"}, 0, "", False, False), False),
    ("채팅방 소속 바로가기 목록", ({"EVA_VH_ListControl_Dblclk"}, 0, "", True, False), False),
    ("광고 카드(하위 컨트롤 없음)", (set(), 0, "", False, False), False),
    ("광고 띠(메인 소속, 웹 화면)", ({"Chrome_WidgetWin_0"}, 0, "", False, True), False),
    ("친구 추가 같은 입력칸 창(독립)", ({"Edit", "EVA_ChildWindow"}, 0, "친구 추가", False, False), True),
    ("입력칸 창(제목 없음)", ({"Edit"}, 0, "", False, False), True),
    ("우리가 연 방에서 뜬 입력칸 창", ({"Edit"}, 0, "", True, False), True),
    ("제목 있는 독립 대화상자(입력칸 없음)", ({"EVA_ChildWindow"}, 0, "알림", False, False), True),
]
for label, args, want in cases:
    check(f"2) 판정: {label} → {'위험' if want else '통과'}", kakao.is_dangerous(*args) == want)

# 기록기: 카톡 쪽으로 가는 글자·키·클릭 메시지를 모두 적는다
sent = []
real_send, real_post = win32api.SendMessage, win32api.PostMessage
TYPING = {win32con.WM_SETTEXT, win32con.WM_CHAR, win32con.WM_KEYDOWN, win32con.WM_KEYUP, win32con.WM_PASTE}
CLICKS = {win32con.WM_LBUTTONDOWN, win32con.WM_LBUTTONUP, win32con.WM_LBUTTONDBLCLK}


def rec_send(h, m, w=0, l=0):
    sent.append((h, m))
    return real_send(h, m, w, l)


def rec_post(h, m, w=0, l=0):
    sent.append((h, m))
    return real_post(h, m, w, l)


win32api.SendMessage, win32api.PostMessage = rec_send, rec_post

# 3) 입력칸이 있는 창(친구 추가 등)이 떠 있다고 하면: 아무것도 입력하지 않고 멈춤
FAKE = 0x7FFF0001
real_scan = kakao.popup_scan
kakao.popup_scan = lambda m=None: [{"hwnd": FAKE, "room": 0,
                                    "desc": ("EVA_Window_Dblclk", 5, (400, 500), (0, 0), ["Edit"], "0x0", "독립")}]
kakao.save_popup_images = lambda hs: None
sent.clear()
for label, fn in [("정확한 이름 열기", lambda: kakao.open_room_safe(NOROOM)),
                  ("검색 결과 고르기", lambda: kakao.open_best_result(NOROOM, [NOROOM])),
                  ("이름 맞춰 열기", lambda: kakao.resolve_and_open(NOROOM))]:
    try:
        fn()
        check(f"3) 위험 창 있을 때 {label}: 멈춤", False, "멈추지 않음")
    except kakao.Unsafe:
        check(f"3) 위험 창 있을 때 {label}: 멈춤, 입력 0건", not [s for s in sent if s[1] in TYPING | CLICKS])
check("3) 위험 창(가짜)으로 간 메시지 0건", not [s for s in sent if s[0] == FAKE])
kakao.popup_scan = real_scan

# 4) 실제 입력: 없는 방 이름 → 검색 결과 읽기 → 비우기. 글자·키는 검색창에만, 클릭은 검색 결과 목록에만
sent.clear()
before = kakao.chat_windows()
hw, title, new, how = kakao.resolve_and_open(NOROOM)
after = kakao.chat_windows()
sl_ok = {kakao.search_list(main)} | {0}
typing_targets = {h for h, m in sent if m in TYPING}
click_targets = {h for h, m in sent if m in CLICKS}
check("4) 없는 방: 열린 창 없음", not hw and not [w for w in after if w not in before], how)
check("4) 글자·키는 검색창에만", typing_targets <= {edit}, f"대상 {len(typing_targets)}곳")
check("4) 결과가 없으니 클릭 0건", not click_targets)
check("4) 검색칸 비워짐", win32gui.GetWindowText(edit) == "")
check("4) 채팅방 입력창(RICHEDIT)으로 간 메시지 0건",
      not [h for h, m in sent if win32gui.IsWindow(h) and win32gui.GetClassName(h) == "RICHEDIT50W"])

# 5) 검색창 찾기 실패 시 멈춤
real_edit = kakao.chat_search_edit
kakao.chat_search_edit = lambda m=None: 0
try:
    kakao.open_room_safe(NOROOM)
    check("5) 검색창 확인 실패 시 멈춤", False)
except kakao.Unsafe:
    check("5) 검색창 확인 실패 시 멈춤", True)
kakao.chat_search_edit = real_edit

# 6) 옛 함수 차단
try:
    pb.open_room("x")
    check("6) 옛 open_room 차단", False)
except RuntimeError:
    check("6) 옛 open_room 차단", True)

win32api.SendMessage, win32api.PostMessage = real_send, real_post
print(f"\n결과: {sum(results)}/{len(results)} 통과")
sys.exit(0 if all(results) else 1)
