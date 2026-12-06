# -*- coding: utf-8 -*-
"""규칙 추출 단위 시험. 모두 지어낸 문장(실제 대화 사용 안 함). 기준일 2026-12-07(월)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from talkbiseo import extract_rules as R  # noqa: E402

ME = "홍길동"
BASE_AT = "2026-12-07T10:00"  # 월요일
ok = fail = 0


def run(text, sender="김철수", dm=False, at=BASE_AT):
    return R.extract_message({"rowid": 1, "room_id": 1, "at": at, "sender": sender, "text": text}, ME, dm)


def kinds(items):
    return sorted(i["kind"] for i in items)


def check(label, cond):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("실패:", label)


def get(items, k):
    return next((i for i in items if i["kind"] == k), None)


# --- 요청받은 일 ---
check("요청 1 해 주세요", kinds(run("견적서 내일까지 보내 주세요")) == ["event", "request"] or "request" in kinds(run("견적서 내일까지 보내 주세요")))
r = get(run("견적서 내일까지 보내 주세요"), "request")
check("요청 1 기한 내일", r and r["due_date"] == "2026-12-08")
check("요청 2 주실 수 있나요", "request" in kinds(run("자료 좀 공유해 주실 수 있나요?")))
check("요청 3 부탁드려요", "request" in kinds(run("발표 자료 검토 부탁드려요")))
check("요청 4 확인 부탁", "request" in kinds(run("계약서 확인 부탁합니다")))
check("요청 5 1:1 방은 신뢰도 높음", get(run("이거 확인해 주세요", dm=True), "request")["confidence"] >
      get(run("이거 확인해 주세요", dm=False), "request")["confidence"])
check("요청 6 내 이름 부르면 높음", get(run("길동님 사진 보내 주세요"), "request")["confidence"] >=
      get(run("사진 보내 주세요"), "request")["confidence"] + 0.15)
check("요청 7 내가 쓴 건 요청 아님", "request" not in kinds(run("자료 보내 주세요", sender=ME)))
check("요청 8 감사 인사만은 없음", run("감사합니다!") == [])
check("요청 9 과거형은 낮음", get(run("자료 보내 주셔서 감사합니다 부탁드려요"), "request")["confidence"] < 0.5)
check("요청 10 금요일까지", get(run("금요일까지 회신 주세요"), "request")["due_date"] == "2026-12-11")
check("요청 11 그냥 잡담 없음", run("오늘 날씨 좋네요") == [])

# --- 내가 약속한 일 ---
check("약속 1 할게요", "promise" in kinds(run("내일 오전에 보내드릴게요", sender=ME)))
check("약속 1 기한", get(run("내일 오전에 보내드릴게요", sender=ME), "promise")["due_date"] == "2026-12-08")
check("약속 2 하겠습니다", "promise" in kinds(run("검토 후 연락드리겠습니다", sender=ME)))
check("약속 3 확인해 볼게요", "promise" in kinds(run("제가 확인해 볼게요", sender=ME)))
check("약속 4 알겠습니다는 약속 아님", "promise" not in kinds(run("네 알겠습니다", sender=ME)))
check("약속 5 어떻게는 약속 아님", "promise" not in kinds(run("이거 어떻게 해요?", sender=ME)))
check("약속 6 남이 쓴 건 아님", "promise" not in kinds(run("제가 보내드릴게요")))
check("약속 7 질문형은 낮음", get(run("제가 할게요?", sender=ME), "promise")["confidence"] < 0.5)
check("약속 8 갈께요(맞춤법 틀림)", "promise" in kinds(run("곧 갈께요", sender=ME)))
check("약속 9 감사하겠습니다 아님", "promise" not in kinds(run("도와주시면 감사하겠습니다", sender=ME)))

# --- 날짜 ---
B = R.dt.date(2026, 12, 7)
check("날짜 오늘", R.parse_date("오늘 저녁에", B) == "2026-12-07")
check("날짜 모레", R.parse_date("모레 봐요", B) == "2026-12-09")
check("날짜 다음 주 수요일", R.parse_date("다음 주 수요일에", B) == "2026-12-16")
check("날짜 이번 주 금요일", R.parse_date("이번주 금요일", B) == "2026-12-11")
check("날짜 12월 24일", R.parse_date("12월 24일 행사", B) == "2026-12-24")
check("날짜 1월 5일은 내년", R.parse_date("1월 5일에 시작", B) == "2027-01-05")
check("날짜 12/20", R.parse_date("12/20 모임", B) == "2026-12-20")
check("날짜 15일", R.parse_date("15일에 만나요", B) == "2026-12-15")
check("날짜 3일 동안은 날짜 아님", R.parse_date("3일 동안 출장", B) is None)
check("날짜 지난 2일은 다음 달", R.parse_date("2일에 봬요", B) == "2027-01-02")
check("날짜 토요일", R.parse_date("토요일에 시간 돼요?", B) == "2026-12-12")

# --- 시간 ---
check("시간 오후 3시", R.parse_time("오후 3시에") == "15:00")
check("시간 오전 10시 반", R.parse_time("오전 10시 반") == "10:30")
check("시간 2시 30분(오후로 봄)", R.parse_time("2시 30분 회의") == "14:30")
check("시간 19:00", R.parse_time("19:00 시작") == "19:00")
check("시간 저녁 7시", R.parse_time("저녁 7시") == "19:00")
check("시간 2시간은 시간 아님", R.parse_time("2시간 걸려요") is None)

# --- 일정 후보 ---
e = get(run("다음 주 화요일 오후 2시에 강남역 회의실에서 회의합니다"), "event")
check("일정 1 날짜·시간·장소", e and e["due_date"] == "2026-12-15" and e["due_time"] == "14:00" and "강남역" in e["place"])
check("일정 2 시간 없이 모임 단어", get(run("15일 송년 모임 있어요"), "event") is not None)
check("일정 3 날짜만·행사 단어 없음은 아님", get(run("15일에 택배 왔어요"), "event") is None)
check("일정 4 질문형은 낮음", get(run("내일 3시에 미팅 가능할까요?"), "event")["confidence"] <
      get(run("내일 3시에 미팅합니다"), "event")["confidence"])

# --- 중복 합치기 ---
msgs = [{"rowid": i, "room_id": 1, "at": BASE_AT, "sender": "김철수", "text": t} for i, t in
        enumerate(["견적서 보내 주세요", "견적서 보내 주세요!", "견적서 보내 주세요"])]
check("중복 합치기", len([i for i in R.extract(msgs, ME) if i["kind"] == "request"]) == 1)
msgs2 = [{"rowid": 1, "room_id": 1, "at": BASE_AT, "sender": "김철수", "text": "견적서 보내 주세요"},
         {"rowid": 2, "room_id": 2, "at": BASE_AT, "sender": "이영희", "text": "견적서 보내 주세요"}]
check("다른 방은 따로", len(R.extract(msgs2, ME)) == 2)

# --- 인사말·답례는 제외 ---
check("인사 1 조문 답례(약속)", "promise" not in kinds(run("바쁘신 중에도 조문해 주셔서 감사드립니다. 잊지 않고 꼭 갚겠습니다", sender=ME)))
check("인사 2 조문 답례(요청)", "request" not in kinds(run("삼가 감사의 말씀 드립니다. 앞으로도 많은 관심 부탁드립니다")))
check("인사 3 결혼 답례", "request" not in kinds(run("결혼식에 와 주셔서 감사합니다. 앞으로 잘 살겠습니다. 지켜봐 주세요")))
check("인사 4 잘 모셨습니다", "promise" not in kinds(run("덕분에 어머니 잘 모셨습니다. 감사 인사 따로 드리겠습니다", sender=ME)))
check("인사 5 안부", "request" not in kinds(run("새해 복 많이 받으시고 건강 챙기세요. 올해도 잘 부탁드립니다")))
check("인사 6 위로", "request" not in kinds(run("따뜻한 위로 정말 감사드립니다 부탁드려요")))
check("인사 7 진짜 요청 + 감사합니다는 남김", (get(run("내일까지 견적서 보내 주세요. 감사합니다"), "request") or {}).get("confidence", 0) >= 0.5)
check("인사 8 감사드립니다만 붙은 건 낮음", get(run("자료 잘 받았습니다 감사드립니다 바랍니다"), "request") is None or
      get(run("자료 잘 받았습니다 감사드립니다 바랍니다"), "request")["confidence"] < 0.6)
# --- 혼잣말·이동 알림은 낮음 ---
check("이동 1 갔다 올게", (get(run("편의점 갔다 올게", sender=ME), "promise") or {"confidence": 0})["confidence"] < 0.5)
check("이동 2 다녀올게요", (get(run("잠깐 은행 다녀올게요", sender=ME), "promise") or {"confidence": 0})["confidence"] < 0.5)
check("이동 3 진짜 약속은 그대로", get(run("내일까지 자료 보내드릴게요", sender=ME), "promise")["confidence"] >= 0.6)
# --- 안내문은 낮춰서 숨김 쪽 ---
ann = "회원님, 가나다센터입니다. 12월 15일 오후 2시 설명회를 안내해 드립니다. 신청 바랍니다"
check("안내 1 서비스 인사 일정 낮음", (get(run(ann), "event") or {"confidence": 0})["confidence"] < 0.5)
check("안내 2 서비스 인사 요청 낮음", (get(run(ann), "request") or {"confidence": 0})["confidence"] < 0.5)
check("안내 3 알려드립니다", (get(run("다음 주 수요일 오후 3시 세미나 일정을 알려드립니다"), "event") or {"confidence": 0})["confidence"] < 0.5)
long_ad = "🎉✨🔥 연말 특별 강좌 🎉 " + "좋은 강의가 준비되어 있습니다. " * 8 + "12월 20일 오후 7시 신청 https://example.com/x 참석 부탁드립니다"
check("안내 4 링크·이모지 많은 장문", (get(run(long_ad), "event") or {"confidence": 0})["confidence"] < 0.5 and
      (get(run(long_ad), "request") or {"confidence": 0})["confidence"] < 0.5)
check("안내 5 보통 일정은 그대로", get(run("내일 오후 3시에 강남역 카페에서 미팅해요"), "event")["confidence"] >= 0.5)
check("안내 6 ~님, 하고 부르는 보통 요청은 그대로", get(run("철수님, 자료 내일까지 보내 주세요", dm=True), "request")["confidence"] >= 0.5)

print(f"규칙 추출 단위 시험: {ok}/{ok + fail} 통과")
sys.exit(1 if fail else 0)
