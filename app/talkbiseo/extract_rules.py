# -*- coding: utf-8 -*-
"""규칙으로 할 일·약속·일정 후보 뽑기(인터넷·AI 없이 PC 안에서만).

항목 형식 dict:
  kind: request(요청받은 일) | promise(내가 약속한 일) | event(일정 후보)
  text, due_date(YYYY-MM-DD|None), due_time(HH:MM|None), place, confidence(0~1),
  msg_rowid, room_id, msg_at, sender
"""
import datetime as dt
import re

WD = "월화수목금토일"

# 요청: 다른 사람이 나에게
REQ_RE = re.compile(
    r"(주세요|주십시오|주실\s?수\s?있(?:나요|을까요|으세요|으신가요|으실까요)|주시겠어요|주시겠습니까|주실래요|주시면\s?(?:감사|좋겠|고맙)"
    r"|부탁(?:드려요|드립니다|드릴게요|해요|합니다|드려도)|부탁\s?(?:좀|해)|해\s?줄\s?수\s?있|해\s?줄래|해\s?줘요?|보내\s?줘|알려\s?줘"
    r"|확인\s?(?:좀\s?)?부탁|회신\s?(?:부탁|바랍니다|주세요)|바랍니다|요청드립니다|요청합니다)")
# 약속: 내가 남에게. ~ㄹ게요/께요, ~겠습니다(인사·감탄 제외)
PROMISE_RE = re.compile(r"((?:하|드리|보내|가|오|챙기|확인하|알려드리|공유하|전달하|준비하|올리|정리하|검토하|연락드리|처리하|참석하|해보|봐드리)겠습니다)")
_LGE = re.compile(r"([가-힣])(게요|께요|게|께)(?=[.!~ㅎ^?\s]|$)")


def _promise_hit(text):
    """~ㄹ게요/~ㄹ께요(앞 글자 받침이 ㄹ) 또는 ~겠습니다(인사·추측 제외). 맞은 부분 또는 None."""
    for m in _LGE.finditer(text):
        c = ord(m[1]) - 0xAC00
        if 0 <= c < 11172 and c % 28 == 8:  # 받침 ㄹ
            return text[max(0, m.start() - 3):m.end()]
    m = PROMISE_RE.search(text)
    return text[max(0, m.start() - 3):m.end()] if m else None
PROMISE_STOP = re.compile(r"(알겠|감사하겠|좋겠|모르겠|되겠|있겠|없겠|그렇겠|맞겠|괜찮겠|힘들겠|어렵겠|아니겠|반갑겠|기쁘겠|고맙겠|하겠지|싶겠)")
PAST_RE = re.compile(r"(했습니다|했어요|했네요|했죠|드렸습니다|드렸어요|보냈습니다|보냈어요|주셨|줘서|주셔서|해주셔서|해 주셔서)")
JOKE_RE = re.compile(r"(ㅋㅋ|ㅎㅎ|ㅋㅎ|농담|ㅠㅠ\s*$)")
QUESTION_END = re.compile(r"\?\s*$")
THANKS_ONLY = re.compile(r"^\s*(감사합니다|고맙습니다|감사해요|수고하셨습니다|좋은\s?하루|안녕하세요)[\s.!~^]*$")

EVENT_WORDS = re.compile(r"(회의|미팅|모임|약속|만나|만남|점심|저녁\s?식사|식사|세미나|행사|예배|강의|교육|발표|면접|진료|방문|워크숍|간담회|총회|설명회|포럼|컨퍼런스|콘퍼런스|웨비나|줌|zoom|ZOOM|Zoom|통화|일정|모입니다|뵙겠습니다|뵐게요|봬요|뵈어요)")
PLACE_RE = re.compile(r"([가-힣A-Za-z0-9]{2,15}(?:역|카페|센터|빌딩|호텔|회의실|사무실|식당|학교|강당|대학교|교회|타워|홀|공원|병원|구청|시청|본사|지점|룸))(?:\s?(?:\d+번\s?출구|\d+층))?")
PLACE_AT = re.compile(r"([가-힣A-Za-z0-9]{2,15})에서\s")
DEADLINE_RE = re.compile(r"까지")
# 카드 승인·결제·배송·광고 같은 알림 글(날짜·시간이 있어도 내 일정이 아님)
NOTICE_RE = re.compile(r"(승인|결제|입금|출금|잔액|이체|배송|택배|송장|\(광고\)|광고|쿠폰|할인|특가|포인트|적립|청구|납부|인증번호|본인확인|발급|해지|가입|구매|주문)")
# 인사·안부·경조사 답례: 요청·약속이 아님
GREET_RE = re.compile(r"(감사의\s?말씀|감사\s?인사|삼가|잘\s?모셨|위로|조문|조의|조화|부의|명복|애도|발인|장례|빈소|상주|문상|경조|"
                      r"결혼식에|화환|축하해\s?주|축하\s?(?:해\s?)?주셔서|축의|복\s?많이|건강하세요|건강\s?챙기|좋은\s?하루|"
                      r"행복한\s?(?:하루|주말|한\s?주|연휴|명절)|즐거운\s?(?:하루|주말|연휴|명절|성탄)|새해|메리\s?크리스마스)")
THANKS_RE = re.compile(r"(감사드립니다|감사드려요|감사합니다|고맙습니다)")
# 혼잣말·이동 알림(~갔다 올게, 다녀올게, 잘게)
MOVE_RE = re.compile(r"(갔다\s?올|다녀\s?올|다녀오겠|갔다\s?오겠|나갈게|들어갈게|들어가겠|잘게|자러|먹을게|씻을게|출발할게|출발하겠|퇴근할게|퇴근하겠|도착할게|갈게요?$|갈게[.!~ㅎ]|올게요?$)")
# 기관·서비스·채널 안내문
ANNOUNCE_RE = re.compile(r"(알려\s?드립니다|안내\s?(?:해\s?)?드립니다|안내드려요|공지|고객님|회원님|수강생\s?여러분|여러분께|"
                         r"문의\s?(?:사항|하기|는)|수신\s?거부|무료\s?수신|바로\s?가기|자세히\s?보기|신청\s?(?:하기|링크|방법)|접수\s?(?:기간|중))")
SERVICE_HELLO = re.compile(r"^\s*\S{1,12}\s?님[,!\s]+\S{1,20}\s?입니다")
URL_RE = re.compile(r"https?://|www\.|\.kr/|\.com/")
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐✅‼⁉]")


def is_greeting(text):
    """경조사·안부 인사: 요청/약속에서 뺌. '감사합니다'만 붙은 진짜 요청은 남김."""
    return bool(GREET_RE.search(text))


def is_announcement(text):
    if ANNOUNCE_RE.search(text) or SERVICE_HELLO.search(text):
        return True
    return len(text) >= 200 and (len(URL_RE.findall(text)) >= 1 or len(EMOJI_RE.findall(text)) >= 3)


AMPM = {"오전": 0, "아침": 0, "새벽": 0, "오후": 12, "저녁": 12, "밤": 12, "낮": 12}


def _d(base, days):
    return (base + dt.timedelta(days=days)).isoformat()


def parse_date(text, base):
    """문장 속 날짜 표현 → YYYY-MM-DD (메시지 날짜 base 기준). 없으면 None."""
    t = text
    if re.search(r"글피", t):
        return _d(base, 3)
    if re.search(r"모레", t):
        return _d(base, 2)
    if re.search(r"내일", t):
        return _d(base, 1)
    if re.search(r"오늘|금일|이따가?|오늘\s?중", t):
        return base.isoformat()
    m = re.search(r"(이번\s?주|금주|다음\s?주|담주|차주|다다음\s?주)\s?([월화수목금토일])(?:요일)?", t)
    if m:
        wk = 0 if m[1].replace(" ", "") in ("이번주", "금주") else (2 if "다다음" in m[1] else 1)
        monday = base - dt.timedelta(days=base.weekday())
        return (monday + dt.timedelta(days=7 * wk + WD.index(m[2]))).isoformat()
    m = re.search(r"(?:(\d{4})\s?[년.\-/]\s?)?(\d{1,2})\s?(?:월|[./])\s?(\d{1,2})\s?일?", t)
    if m and not re.search(r"\d{1,2}[./]\d{1,2}[./]?\d{3,}", m[0]):
        y = int(m[1]) if m[1] else base.year
        try:
            d = dt.date(y, int(m[2]), int(m[3]))
        except ValueError:
            d = None
        if d:
            if not m[1] and d < base - dt.timedelta(days=60):  # 이미 많이 지난 날짜면 내년
                d = d.replace(year=y + 1)
            return d.isoformat()
    m = re.search(r"(?<![\d.])(\d{1,2})일\s?(?:\(([월화수목금토일])\)|([월화수목금토일])요일)?", t)
    if m and not re.search(r"\d+일\s?(?:동안|간|째|전|후|만에)", t):
        day = int(m[1])
        if 1 <= day <= 31:
            y, mo = base.year, base.month
            if day < base.day - 3:  # 이번 달에서 이미 지났으면 다음 달
                mo += 1
                if mo > 12:
                    y, mo = y + 1, 1
            try:
                return dt.date(y, mo, day).isoformat()
            except ValueError:
                return None
    m = re.search(r"(?<![이다음주])\s?([월화수목금토일])요일", t)
    if m:
        ahead = (WD.index(m[1]) - base.weekday()) % 7
        return _d(base, ahead or 7)
    return None


def parse_time(text):
    """오전/오후 h시 (m분|반), hh:mm → HH:MM. 없으면 None."""
    m = re.search(r"(오전|오후|아침|저녁|밤|낮|새벽)?\s?(\d{1,2})\s?시(?![작간험즌장청민설각])\s?(?:(\d{1,2})\s?분|(반))?", text)
    if m and not re.search(r"\d+\s?시간", m[0] + text[m.end():m.end() + 2]):
        h = int(m[2])
        mi = int(m[3]) if m[3] else (30 if m[4] else 0)
        if m[1]:
            if AMPM[m[1]] == 12 and h < 12:
                h += 12
            if m[1] in ("오전", "아침", "새벽") and h == 12:
                h = 0
        elif 1 <= h <= 7:  # 오전/오후가 없고 1~7시면 보통 오후
            h += 12
        if 0 <= h <= 23 and 0 <= mi <= 59:
            return f"{h:02d}:{mi:02d}"
    m = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", text)
    if m:
        h = int(m[1])
        pre = text[max(0, m.start() - 3):m.start()]
        if "오후" in pre and h < 12:
            h += 12
        return f"{h:02d}:{m[2]}"
    return None


def parse_place(text):
    m = PLACE_RE.search(text)
    if m:
        return m[0].strip()
    m = PLACE_AT.search(text + " ")
    if m and not re.fullmatch(r"(여기|거기|저기|어디|회사|집|단톡|카톡|이번|다음|오늘|내일)", m[1]):
        return m[1]
    return ""


def _short(text, n=120):
    s = re.sub(r"\s+", " ", text or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def _mentions_me(text, me):
    if not me:
        return False
    given = me[1:] if len(me) == 3 else me  # 성 빼고 부르는 경우
    return me in text or (len(given) >= 2 and re.search(re.escape(given) + r"\s?(님|씨|아|야|대표|선생|교수)", text) is not None)


def extract_message(m, me, room_is_dm, room_is_channel=False):
    """메시지 하나에서 항목들. m: {rowid, room_id, at, sender, text}."""
    text = (m["text"] or "").strip()
    if not text or len(text) > 1500 or THANKS_ONLY.match(text):
        return []
    try:
        base = dt.date.fromisoformat((m["at"] or "")[:10])
    except ValueError:
        base = dt.date.today()
    mine = bool(me) and m["sender"] == me
    items = []
    due = parse_date(text, base)
    tm = parse_time(text)
    common = {"msg_rowid": m["rowid"], "room_id": m["room_id"], "msg_at": m["at"], "sender": m["sender"],
              "text": _short(text)}

    notice = bool(NOTICE_RE.search(text))
    announce = is_announcement(text)
    greet = is_greeting(text)

    def conf(c):
        if room_is_channel:  # 가게·서비스 채널의 안내 글
            c -= 0.3
        if notice:
            c -= 0.25
        if announce:  # 기관·서비스 공지형 글
            c -= 0.4
            if len(text) >= 200 and (URL_RE.search(text) or len(EMOJI_RE.findall(text)) >= 3):
                c -= 0.1
        if PAST_RE.search(text):
            c -= 0.3
        if JOKE_RE.search(text):
            c -= 0.2
        return round(max(0.05, min(0.95, c)), 2)

    if not mine and REQ_RE.search(text) and not greet:
        c = 0.55
        if THANKS_RE.search(text) and not re.search(r"(부탁|주세요|주실|주시면|해\s?줘|요청|회신|바랍니다)", THANKS_RE.sub("", text)):
            c -= 0.3  # '감사드립니다'가 요청 표현으로 잘못 잡힌 경우
        if (room_is_dm and not room_is_channel) or _mentions_me(text, me):
            c += 0.2
        if due or DEADLINE_RE.search(text):
            c += 0.1
        items.append(dict(common, kind="request", due_date=due, due_time=tm, place="", confidence=conf(c)))
    if mine:
        pm = _promise_hit(text)
        if pm and not PROMISE_STOP.search(pm) and not greet:
            c = 0.6 + (0.1 if due else 0)
            if QUESTION_END.search(text):
                c -= 0.25
            if MOVE_RE.search(text):  # 혼잣말·이동 알림
                c -= 0.35
            if THANKS_RE.search(text) and len(text) > 60:  # 답례 인사 속 '~하겠습니다'
                c -= 0.2
            items.append(dict(common, kind="promise", due_date=due, due_time=tm, place="", confidence=conf(c)))
    ev_word = EVENT_WORDS.search(text)
    if due and (tm or ev_word) and not ((notice or room_is_channel) and not ev_word):
        place = parse_place(text)
        c = 0.45 + (0.2 if tm else 0) + (0.15 if EVENT_WORDS.search(text) else 0) + (0.05 if place else 0)
        if QUESTION_END.search(text):
            c -= 0.15
        items.append(dict(common, kind="event", due_date=due, due_time=tm, place=place, confidence=conf(c)))
    return items


def norm_key(it):
    t = re.sub(r"[^가-힣A-Za-z0-9]", "", it["text"])[:40]
    return f"{it['kind']}|{it['room_id']}|{t}|{it.get('due_date') or ''}"


def dedupe(items):
    """같은 내용(같은 방·같은 종류·비슷한 글·같은 기한)은 하나로. 신뢰도 높은 것을 남김."""
    from difflib import SequenceMatcher
    out = []
    for it in sorted(items, key=lambda x: -x["confidence"]):
        dup = False
        for o in out:
            if o["kind"] == it["kind"] and o["room_id"] == it["room_id"] and o.get("due_date") == it.get("due_date") \
                    and SequenceMatcher(None, o["text"], it["text"]).ratio() >= 0.85:
                dup = True
                break
        if not dup:
            out.append(it)
    for it in out:
        it["key"] = norm_key(it)
    return out


def extract(msgs, me, dm_rooms=(), channel_rooms=()):
    """msgs: 메시지 목록. dm_rooms: 1:1 방 id 집합. channel_rooms: 채널(보낸 사람이 상대 한 명뿐인 안내 방) id 집합."""
    items = []
    for m in msgs:
        items.extend(extract_message(m, me, m["room_id"] in dm_rooms, m["room_id"] in channel_rooms))
    return dedupe(items)
