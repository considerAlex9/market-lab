"""비밀번호 잠금 — 사이트에 올라가는 모든 자료는 암호문으로만 저장한다.

비밀번호 → PBKDF2(SHA-256, 25만 번) 로 열쇠를 만들고 AES-GCM 으로 암호화한다.
소금(salt)은 enc/salt.json 하나를 모든 파일이 같이 쓴다 → 브라우저는 열쇠를 한 번만 만들면 됨 (파일마다 iv 는 따로).
비밀번호는 환경변수 SITE_PASSWORD (.env 또는 깃허브 비밀 보관함).
"""
import base64
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENC = ROOT / "enc"
ITERATIONS = 250_000
_keys = {}


def _b64(x):
    return base64.b64encode(x).decode()


def salt():
    p = ENC / "salt.json"
    if not p.exists():
        ENC.mkdir(exist_ok=True)
        p.write_text(json.dumps({"v": 1, "iter": ITERATIONS, "salt": _b64(os.urandom(16))}), encoding="utf-8")
    return json.loads(p.read_text(encoding="utf-8"))


def _key(password):
    s = salt()
    k = (password, s["salt"])
    if k not in _keys:
        _keys[k] = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(s["salt"]), s["iter"], 32)
    return _keys[k]


def seal(name, obj, password):
    """enc/<name>.json 에 암호문으로 저장"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = os.urandom(12)
    ct = AESGCM(_key(password)).encrypt(iv, json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), None)
    ENC.mkdir(exist_ok=True)
    (ENC / f"{name}.json").write_text(json.dumps({"iv": _b64(iv), "ct": _b64(ct)}), encoding="utf-8")


def open_(name, password, default=None):
    """enc/<name>.json 을 풀어서 돌려줌 (없거나 못 풀면 default)"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    p = ENC / f"{name}.json"
    if not p.exists():
        return default
    try:
        box = json.loads(p.read_text(encoding="utf-8"))
        d = base64.b64decode
        return json.loads(AESGCM(_key(password)).decrypt(d(box["iv"]), d(box["ct"]), None))
    except Exception:  # noqa: BLE001
        return default
