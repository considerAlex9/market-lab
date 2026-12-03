"""공통 도구 — 환경변수, 인터넷 요청, 네이버 일봉, 다트, 저장.

키는 .env(내 컴퓨터) 또는 깃허브 비밀 보관함(자동 실행)에서 읽는다. 값은 화면에 출력하지 않는다.
"""
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"          # 수집 결과(암호화 전) — 저장소에 올리지 않음
KST = timezone(timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
KEYS = ("KIS_APP_KEY", "KIS_APP_SECRET", "DART_API_KEY", "SITE_PASSWORD")


def env():
    e = {}
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if k.strip() in KEYS:
                    e[k.strip()] = v.strip()
    e.update({k: v for k, v in os.environ.items() if k in KEYS and v})
    return e


def now():
    return datetime.now(KST)


def get(url, raw=False, headers=None, tries=3, timeout=30):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers or UA), timeout=timeout) as r:
                b = r.read()
                return b if raw else json.loads(b)
        except urllib.error.HTTPError as e:
            if e.code in (400, 403, 404):
                raise
            last = e
        except Exception as e:  # noqa: BLE001 — 외부 자료는 잠깐 실패할 수 있음
            last = e
        time.sleep(1.5 * (i + 1))
    raise last


def num(s):
    s = str(s or "").replace(",", "").replace("+", "").replace("%", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def save(name, obj):
    DATA.mkdir(exist_ok=True)
    (DATA / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def load(name, default=None):
    try:
        return json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ---------------- 네이버 ----------------
def naver_bars(code, count=120):
    """네이버 fchart 일봉 → [[YYYY-MM-DD, 시가, 고가, 저가, 종가, 거래량], ...] (오래된 것부터)"""
    xml = get(f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count={count}&requestType=0",
              raw=True).decode("euc-kr", "replace")
    out = []
    for d in re.findall(r'data="([^"]+)"', xml):
        dt, o, h, l, c, v = d.split("|")
        if float(c) > 0:
            out.append([f"{dt[:4]}-{dt[4:6]}-{dt[6:]}", float(o), float(h), float(l), float(c), float(v)])
    return out


def naver_group(kind, no):
    """네이버 업종(industry)·테마(theme) 구성 종목 전체"""
    out, page = [], 1
    while True:
        d = get(f"https://m.stock.naver.com/api/stocks/{kind}/{no}?page={page}&pageSize=100")
        out += d.get("stocks") or []
        if not d.get("stocks") or len(out) >= d.get("totalCount", 0):
            return out
        page += 1


def naver_universe():
    """코스피·코스닥 전 종목 (시가총액 순) → [{code, name, market, mcap, chg1, tv, halted}]"""
    out = []
    for mk in ("KOSPI", "KOSDAQ"):
        page = 1
        while True:
            d = get(f"https://m.stock.naver.com/api/stocks/marketValue/{mk}?page={page}&pageSize=100")
            st = d.get("stocks") or []
            for x in st:
                if x.get("stockEndType") != "stock":
                    continue
                out.append({"code": x["itemCode"], "name": x["stockName"], "market": mk,
                            "mcap": num(x.get("marketValueRaw")) or 0, "chg1": (num(x.get("fluctuationsRatio")) or 0) / 100,
                            "tv": num(x.get("accumulatedTradingValueRaw")) or 0,
                            "halted": (x.get("tradeStopType") or {}).get("name") == "HALTED"})
            if not st or page * 100 >= d.get("totalCount", 0):
                break
            page += 1
    return out


# ---------------- 다트 ----------------
DART = "https://opendart.fss.or.kr/api"


def dart(path, key, raw=False, **params):
    q = urllib.parse.urlencode({"crtfc_key": key, **params})
    for i in range(3):
        try:
            with urllib.request.urlopen(f"{DART}/{path}?{q}", timeout=60) as r:
                b = r.read()
            return b if raw else json.loads(b)
        except Exception:  # noqa: BLE001
            if i == 2:
                raise
            time.sleep(2 * (i + 1))


def dart_list(key, bgn, end, **params):
    """기간 안 공시 목록 전체 (100건씩 넘겨 가며) — 회사를 정하지 않으면 최대 3개월"""
    out, page = [], 1
    while True:
        d = dart("list.json", key, bgn_de=bgn, end_de=end, page_no=page, page_count=100, **params)
        if d.get("status") == "013":
            return out
        if d.get("status") != "000":
            raise RuntimeError(f"다트 {d.get('status')} {d.get('message')}")
        out += d.get("list", [])
        if page >= int(d.get("total_page") or 1):
            return out
        page += 1


def dart_text(key, rcept_no):
    """공시 본문 → 태그를 걷어 낸 글"""
    z = zipfile.ZipFile(io.BytesIO(dart("document.xml", key, raw=True, rcept_no=rcept_no)))
    t = " ".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t)


def dart_url(rcept_no):
    return f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={rcept_no}"


def reaction(bars, day, ns=(1, 3, 5)):
    """공시일(그날 장 중·뒤 구분이 없어 '공시일 종가 → n거래일 뒤 종가'와 '전일 → 공시일')"""
    ds = [b[0] for b in bars]
    i = next((k for k, d in enumerate(ds) if d >= day), None)
    if i is None or i == 0:
        return {}
    c = [b[4] for b in bars]
    out = {"d0": round(c[i] / c[i - 1] - 1, 4)}
    for n in ns:
        if i + n < len(c):
            out[f"d{n}"] = round(c[i + n] / c[i - 1] - 1, 4)
    return out
