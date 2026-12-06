# -*- coding: utf-8 -*-
"""톡비서 피클 미니앱 서버(app.py).
PC 톡비서가 Supabase에 올린 암호문을 풀어 휴대폰 화면(index.html)에 주고,
휴대폰에서 쓴 글을 암호화해 '보내기 대기열'에 넣는다. PC 톡비서가 그 글을 카톡 입력창에 초안으로만 띄우고,
실제 보내기(엔터)는 사용자가 PC에서 직접 한다.

★ 아래 네 칸을 채워야 동작합니다(채우는 법: README.txt). 이 파일에는 열쇠가 들어가니 남과 공유하지 마세요.
"""
SUPABASE_URL = ""
PUBLISHABLE_KEY = ""   # Supabase → Project Settings → API Keys → Publishable key (sb_publishable_…)
VIEW_KEY = ""          # 톡비서 설정 → [휴대폰용 열쇠 보기] → '보기 열쇠' 뒤의 글자
QUEUE_KEY = ""         # 톡비서 설정 → [휴대폰용 열쇠 보기] → '대기열 열쇠' 뒤의 글자

import base64
import datetime as dt
import json
import os
import struct
import urllib.error
import urllib.request

from flask import Flask, jsonify, request, send_from_directory

# 시험용: 파일 상수가 비어 있으면 환경 변수에서 읽음(PC 시험 때만 씀)
SUPABASE_URL = (os.environ.get("TB_SUPABASE_URL") or SUPABASE_URL).rstrip("/")
PUBLISHABLE_KEY = PUBLISHABLE_KEY or os.environ.get("TB_PUBLISHABLE_KEY", "")
VIEW_KEY = VIEW_KEY or os.environ.get("TB_VIEW_KEY", "")
QUEUE_KEY = QUEUE_KEY or os.environ.get("TB_QUEUE_KEY", "")
MAX_BYTES = 180_000          # 피클 응답 한도(192KB)보다 조금 작게
TIMEOUT = 7                  # 피클 요청 한도(10초) 안에서
KST = dt.timezone(dt.timedelta(hours=9))

app = Flask(__name__)
HERE = os.path.dirname(os.path.abspath(__file__))


# ======================= AES-256-GCM =======================
# cryptography가 있으면 그것을, 없으면 표준 라이브러리만 쓰는 순수 파이썬 구현을 씀(결과는 같음).
def _build_sbox():
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ (((q << 1) | (q >> 7)) & 0xFF) ^ (((q << 2) | (q >> 6)) & 0xFF) ^ \
            (((q << 3) | (q >> 5)) & 0xFF) ^ (((q << 4) | (q >> 4)) & 0xFF)
        sbox[p] = x ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


_SBOX = _build_sbox()


def _xt(a):
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _expand_key(key):
    nk, nr = len(key) // 4, {16: 10, 24: 12, 32: 14}[len(key)]
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _xt(rcon)
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(nr + 1)]


def _encrypt_block(rk, block):
    s = [b ^ k for b, k in zip(block, rk[0])]
    nr = len(rk) - 1
    for r in range(1, nr + 1):
        s = [_SBOX[b] for b in s]
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]  # ShiftRows(열 우선 배치)
        if r != nr:
            m = []
            for c in range(4):
                a = s[4 * c:4 * c + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                m += [a[i] ^ t ^ _xt(a[i] ^ a[(i + 1) % 4]) for i in range(4)]
            s = m
        s = [b ^ k for b, k in zip(s, rk[r])]
    return bytes(s)


def _gmul(x, y):
    r = 0xE1 << 120
    z = 0
    for i in range(127, -1, -1):
        if (y >> i) & 1:
            z ^= x
        x = (x >> 1) ^ r if x & 1 else x >> 1
    return z


def _ghash(h, aad, ct):
    def blocks(b):
        b = b + bytes((-len(b)) % 16)
        return [int.from_bytes(b[i:i + 16], "big") for i in range(0, len(b), 16)]
    y = 0
    for blk in blocks(aad) + blocks(ct) + [(len(aad) * 8) << 64 | (len(ct) * 8)]:
        y = _gmul(y ^ blk, h)
    return y


def _gcm_ctr(rk, j0, data):
    out = bytearray()
    ctr = struct.unpack(">I", j0[12:])[0]
    for i in range(0, len(data), 16):
        ctr = (ctr + 1) & 0xFFFFFFFF
        ks = _encrypt_block(rk, j0[:12] + struct.pack(">I", ctr))
        out += bytes(a ^ b for a, b in zip(data[i:i + 16], ks))
    return bytes(out)


def pure_encrypt(key, nonce, pt, aad):
    rk = _expand_key(key)
    h = int.from_bytes(_encrypt_block(rk, bytes(16)), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    ct = _gcm_ctr(rk, j0, pt)
    tag = (_ghash(h, aad, ct) ^ int.from_bytes(_encrypt_block(rk, j0), "big")).to_bytes(16, "big")
    return ct + tag


def pure_decrypt(key, nonce, data, aad):
    import hmac
    ct, tag = data[:-16], data[-16:]
    rk = _expand_key(key)
    h = int.from_bytes(_encrypt_block(rk, bytes(16)), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    want = (_ghash(h, aad, ct) ^ int.from_bytes(_encrypt_block(rk, j0), "big")).to_bytes(16, "big")
    if not hmac.compare_digest(want, tag):
        raise ValueError("풀 수 없음(열쇠가 다르거나 내용이 바뀜)")
    return _gcm_ctr(rk, j0, ct)


try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as _AESGCM
    CRYPTO = "cryptography"
except Exception:  # 피클 환경에 없으면 순수 파이썬
    _AESGCM = None
    CRYPTO = "pure-python"
if os.environ.get("TB_FORCE_PURE") == "1":
    _AESGCM, CRYPTO = None, "pure-python"


def seal(key_b64, obj, aad):
    key, nonce = base64.b64decode(key_b64), os.urandom(12)
    pt = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    ct = _AESGCM(key).encrypt(nonce, pt, aad.encode()) if _AESGCM else pure_encrypt(key, nonce, pt, aad.encode())
    return base64.b64encode(ct).decode(), base64.b64encode(nonce).decode()


def unseal(key_b64, cipher, nonce, aad):
    key, n, data = base64.b64decode(key_b64), base64.b64decode(nonce), base64.b64decode(cipher)
    pt = _AESGCM(key).decrypt(n, data, aad.encode()) if _AESGCM else pure_decrypt(key, n, data, aad.encode())
    return json.loads(pt.decode("utf-8"))


# ======================= Supabase =======================
class Fail(Exception):
    pass


def _rest(method, path, body=None):
    if not PUBLISHABLE_KEY:
        raise Fail("app.py 맨 위 PUBLISHABLE_KEY 칸이 비어 있어요")
    req = urllib.request.Request(SUPABASE_URL + "/rest/v1/" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"apikey": PUBLISHABLE_KEY, "Content-Type": "application/json",
                                          "Prefer": "return=minimal"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise Fail("키가 맞지 않아요(Publishable key 확인)")
        if e.code == 404:
            raise Fail("Supabase 표가 없어요(setup.sql 실행 필요)")
        raise Fail(f"Supabase 오류 {e.code}")
    except Exception as e:
        raise Fail(f"Supabase 연결 실패({type(e).__name__})")


def load_all():
    if not VIEW_KEY:
        raise Fail("app.py 맨 위 VIEW_KEY 칸이 비어 있어요")
    rows = _rest("GET", "tb_items?select=id,kind,cipher,nonce,updated_at") or []
    today = dt.datetime.now(KST).date().isoformat()
    out = {"summary": {}, "todo": [], "plan": [], "rooms": [], "bad": 0}
    for r in rows:
        try:
            d = unseal(VIEW_KEY, r["cipher"], r["nonce"], "tb_items:" + r["id"])
        except Exception:
            out["bad"] += 1
            continue
        if r["id"] == "summary":
            out["summary"] = d
        elif r["id"] == "rooms":
            out["rooms"] = d.get("rooms", [])
        elif r["kind"] in ("todo", "plan"):
            if d.get("due_date") and d["due_date"] < today:
                continue  # 지난 항목은 빼기
            out[r["kind"]].append(d)
    key = lambda d: (d.get("due_date") is None, d.get("due_date") or "", d.get("due_time") or "")  # noqa: E731
    out["todo"].sort(key=key)
    out["plan"].sort(key=key)
    return out


def shrink(data):
    """응답이 피클 한도를 넘지 않게 줄이기(방 목록 → 할 일·일정 순서로)."""
    def size():
        return len(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    while size() > MAX_BYTES:
        if len(data["rooms"]) > 100:
            data["rooms"] = data["rooms"][:len(data["rooms"]) * 3 // 4]
        elif len(data["todo"]) + len(data["plan"]) > 20:
            big = "todo" if len(data["todo"]) >= len(data["plan"]) else "plan"
            data[big] = data[big][:len(data[big]) * 3 // 4]
            data["trimmed"] = True
        else:
            break
    return data


# ======================= 화면 · API =======================
@app.route("/")
def index():
    return send_from_directory(HERE, "index.html")


@app.route("/api/data")
def api_data():
    try:
        d = shrink(load_all())
        d["crypto"] = CRYPTO
        d["now"] = dt.datetime.now(KST).isoformat(timespec="minutes")
        return jsonify(ok=True, **d)
    except Fail as e:
        return jsonify(ok=False, error=str(e)), 200


@app.route("/api/send", methods=["POST"])
def api_send():
    try:
        b = request.get_json(silent=True) or {}
        room, text = str(b.get("room", "")).strip(), str(b.get("text", ""))
        if not QUEUE_KEY:
            raise Fail("app.py 맨 위 QUEUE_KEY 칸이 비어 있어요")
        if not 1 <= len(text.strip()) <= 1000:
            raise Fail("글은 1~1000자로 써 주세요")
        if room not in load_all()["rooms"]:
            raise Fail("보낼 수 있는 방 목록에 없는 방이에요")
        ci, no = seal(QUEUE_KEY, {"room": room, "text": text, "made_at": dt.datetime.now(KST).isoformat(timespec="seconds")},
                      "tb_queue")
        _rest("POST", "tb_queue", {"cipher": ci, "nonce": no, "status": "pending"})
        return jsonify(ok=True, message="PC로 넘겼어요. PC 톡비서 '보내기' 화면에서 [카톡에 초안 띄우기]를 눌러야 "
                                        "카톡 입력창에 들어가고, 보내기(엔터)는 PC에서 직접 하셔야 해요.")
    except Fail as e:
        return jsonify(ok=False, error=str(e)), 200


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8790")))
