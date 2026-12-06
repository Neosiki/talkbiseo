# -*- coding: utf-8 -*-
"""방 이름 비교·정리. OCR이 자주 헷갈리는 글자를 같은 것으로 보고 비교한다."""
import difflib
import re

# 한글 자모: 초성 19, 중성 21, 종성 28
_L = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_V = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_T = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"

# OCR 혼동 묶음(같은 묶음이면 같은 글자로 본다)
_L_CONF = {"ㄷ": "ㄷ", "ㅌ": "ㄷ", "ㄹ": "ㄷ", "ㅅ": "ㅇ", "ㅇ": "ㅇ", "ㅂ": "ㅁ", "ㅁ": "ㅁ"}
_V_CONF = {"ㅗ": "ㅡ", "ㅜ": "ㅡ", "ㅡ": "ㅡ", "ㅓ": "ㅏ", "ㅏ": "ㅏ", "ㅐ": "ㅔ", "ㅔ": "ㅔ", "ㅛ": "ㅠ", "ㅠ": "ㅠ"}
_T_CONF = {"ㅁ": "ㅁ", "ㅂ": "ㅁ", "ㅇ": "ㅁ", "ㄹ": "ㄹ", "ㄴ": "ㄴ"}

_DOTS = "•·ㆍ‧∙・"


def norm(s):
    """비교용 정리: 공백·말줄임 제거, 소문자, 가운뎃점 통일, 'AI'(OCR이 '시'로 읽음)·0/O 통일."""
    s = (s or "").strip()
    s = re.sub(r"(\.\.\.|…)+$", "", s)
    for d in _DOTS:
        s = s.replace(d, ".")
    s = s.replace("AI", "시").replace("Al", "시").replace("A1", "시")
    s = re.sub(r"\s+", "", s).lower()
    s = s.replace("0", "o")
    return s


def jamo(s):
    """한글을 자모로 풀고 혼동 묶음으로 바꾼 문자열."""
    out = []
    for ch in s:
        c = ord(ch)
        if 0xAC00 <= c <= 0xD7A3:
            i = c - 0xAC00
            l, v, t = _L[i // 588], _V[(i % 588) // 28], _T[i % 28]
            out.append(_L_CONF.get(l, l))
            out.append(_V_CONF.get(v, v))
            if t != " ":
                out.append(_T_CONF.get(t, t))
        else:
            out.append(ch)
    return "".join(out)


def sim(a, b):
    """0~1. 글자 단위와 자모 단위(혼동 보정) 중 큰 값."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    r1 = difflib.SequenceMatcher(None, na, nb).ratio()
    ja, jb = jamo(na), jamo(nb)
    r2 = difflib.SequenceMatcher(None, ja, jb).ratio()
    return max(r1, r2)


def head_sim(ocr, title):
    """OCR 이름이 창 폭 때문에 잘렸을 수 있으므로, 실제 제목의 앞부분(OCR 길이만큼)과도 비교."""
    s = sim(ocr, title)
    n = len(norm(ocr))
    cut = bool(re.search(r"(\.\.\.|…|,)\s*$", ocr or "")) or n >= 14  # 말줄임이 있거나 칸을 꽉 채운 긴 이름만
    if cut and n >= 4 and len(norm(title)) > n:
        nt = norm(title)[:n]
        s = max(s, difflib.SequenceMatcher(None, jamo(norm(ocr)), jamo(nt)).ratio() * 0.95)
    return s


def good_match(ocr, title, threshold=0.72):
    """OCR 이름과 실제 창 제목이 같은 방이라고 볼 만한가."""
    if not ocr or not title:
        return False
    if len(norm(ocr)) <= 5:  # 짧은 이름은 한두 글자 차이로 다른 방이 되기 쉬움
        threshold = max(threshold, 0.9)
    return head_sim(ocr, title) >= threshold


def clean_name(raw):
    """목록 칸 이름 줄에서 아이콘·인원수·꼬리 기호를 뗀다. (이름, 인원수)"""
    s = (raw or "").strip()
    s = re.sub(r"^[0OoQ©®@○◎●]\s+", "", s)            # 방 종류 아이콘이 글자로 읽힘(띄어 있음)
    s = re.sub(r"^[0O](?=[가-힣])", "", s)               # 붙어 있는 아이콘(0윤…, O의…)
    # 뒤쪽 알림끔·고정 아이콘이 기호/한자로 읽힌 것(%, ★, ′墜 등)
    for _ in range(3):
        s2 = re.sub(r"\s+(?:[^\w가-힣\]\)]{1,3}|[^\x00-\x7f가-힣ㄱ-ㅎㅏ-ㅣ]{1,3}[^\w가-힣]*)$", "", s)
        s2 = re.sub(r"\s+[^\w가-힣\]\)]{1,2}$", "", s2)
        if s2 == s:
            break
        s = s2
    m = re.fullmatch(r"(.*?\S)\s+(\d{1,5})", s)      # 단톡방 이름 뒤 회색 인원수
    if m:
        return m[1].strip(), m[2]
    return s.strip(), ""
