"""② 실적 시즌 센터 — 한국 잠정실적 공시(숫자 읽기 + 주가 반응) · 미국 실적 일정과 반응.

한국: 다트 '영업(잠정)실적(공정공시)'·'매출액또는손익구조' 본문에서 매출·영업이익·순이익의
      당기 값과 전년 동기 대비 증감률을 읽는다. 이미 읽은 공시는 state_earn 에 두고 다시 받지 않음
미국: 나스닥 실적 일정(앞으로 2주 · 지난 1주), 시총 100억 달러 이상. 지난 발표는 야후 일봉으로 반응
"""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import common as C

KR_DAYS = 45
ROWS = [("rev", r"매출액"), ("op", r"영업이익"), ("ni", r"(?:지배기업\s*소유주지분\s*)?당기순이익")]
TOK = r"(-?[\d,]+(?:\.\d+)?|-)"
UNIT = [("조원", 1e12), ("억원", 1e8), ("백만원", 1e6), ("천원", 1e3), ("원", 1)]


def parse_kr(text):
    """잠정실적 본문 → {rev, op, ni: {cur, yoy_base, yoy, qoq}} (원 단위)"""
    m = re.search(r"단위\s*[:：]\s*(조원|억원|백만원|천원|원)", text)
    mul = dict(UNIT).get(m.group(1), 1e6) if m else 1e6
    out = {}
    for k, pat in ROWS:
        r = re.search(pat + r"\s*당해실적\s+" + r"\s+".join([TOK, TOK, TOK, r"(\S+)", TOK, TOK]), text)
        if not r:
            continue
        g = [C.num(x) if x not in ("-",) else None for x in r.groups()]
        cur, prev, qoq, base, yoy = g[0], g[1], g[2], g[4], g[5]
        if cur is None:
            continue
        out[k] = {"cur": cur * mul, "base": base * mul if base is not None else None,
                  "yoy": yoy / 100 if yoy is not None else None, "qoq": qoq / 100 if qoq is not None else None,
                  "prev": prev * mul if prev is not None else None}
    if not out:                                  # '매출액또는손익구조' 형식: 당해 · 직전 사업연도 · 증감금액 · 증감비율
        for k, pat in ROWS:
            r = re.search(r"-\s*" + pat + r"\s+" + r"\s+".join([TOK, TOK, TOK, TOK]), text)
            if r:
                cur, base, _diff, pct = [C.num(x) if x != "-" else None for x in r.groups()]
                if cur is not None:
                    out[k] = {"cur": cur * mul, "base": base * mul if base is not None else None,
                              "yoy": pct / 100 if pct is not None else None, "qoq": None, "prev": None}
        pm = re.search(r"시작일\s*(20\d\d-\d\d-\d\d)\s*20\d\d-\d\d-\d\d\s*-\s*종료일\s*(20\d\d-\d\d-\d\d)", text)
        if pm:
            out["period"] = [pm.group(1), pm.group(2)]
        return out
    pm = re.search(r"당기실적\s*(20\d\d[.\-]\d\d[.\-]\d\d)\s*~\s*(20\d\d[.\-]\d\d[.\-]\d\d)", text)
    if pm:
        out["period"] = [pm.group(1).replace(".", "-"), pm.group(2).replace(".", "-")]
    return out


def korea(key, password, log):
    import lock
    t = C.now()
    rows = C.dart_list(key, (t - timedelta(days=KR_DAYS)).strftime("%Y%m%d"), t.strftime("%Y%m%d"), pblntf_ty="I")
    rows = [r for r in rows if r.get("corp_cls") in ("Y", "K") and r.get("stock_code")
            and re.search(r"잠정\)?실적|매출액또는손익구조", r["report_nm"].replace(" ", ""))]
    cache = lock.open_("state_earn", password, {}) or {}
    todo = [r for r in rows if r["rcept_no"] not in cache]

    def one(r):
        try:
            return r["rcept_no"], parse_kr(C.dart_text(key, r["rcept_no"]))
        except Exception:  # noqa: BLE001
            return r["rcept_no"], None
    with ThreadPoolExecutor(max_workers=4) as ex:
        for k, v in ex.map(one, todo):
            if v is not None:
                cache[k] = v
    keep = {r["rcept_no"] for r in rows}
    lock.seal("state_earn", {k: v for k, v in cache.items() if k in keep}, password)
    uni = {u["code"]: u for u in C.naver_universe()}
    codes = sorted({r["stock_code"] for r in rows if r["stock_code"] in uni})

    def bars(c):
        try:
            return c, C.naver_bars(c, KR_DAYS + 30)
        except Exception:  # noqa: BLE001
            return c, []
    with ThreadPoolExecutor(max_workers=8) as ex:
        B = dict(ex.map(bars, codes))
    items, seen = [], set()
    for r in sorted(rows, key=lambda r: r["rcept_no"], reverse=True):
        p = cache.get(r["rcept_no"]) or {}
        c = r["stock_code"]
        if c not in uni or not (p.get("rev") or p.get("op")) or (c, r["rcept_dt"]) in seen:
            continue
        seen.add((c, r["rcept_dt"]))
        d = r["rcept_dt"]
        day = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        items.append({"date": day, "code": c, "name": uni[c]["name"], "market": uni[c]["market"], "mcap": uni[c]["mcap"],
                      "title": re.sub(r"\s+", " ", r["report_nm"]).strip(), "rcept_no": r["rcept_no"],
                      "monthly": "매출액또는손익구조" not in r["report_nm"].replace(" ", "") and bool(p.get("period")) and
                                 (date.fromisoformat(p["period"][1]) - date.fromisoformat(p["period"][0])).days < 40,
                      **{k: p.get(k) for k in ("rev", "op", "ni", "period")}, "react": C.reaction(B.get(c) or [], day)})
    log(f"  한국 잠정실적 {len(items)}건 (새로 읽은 공시 {len(todo)}건)")
    return items


# ---------------- 미국 ----------------
NQ = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
      "Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
WHEN = {"time-pre-market": "장 시작 전", "time-after-hours": "장 마감 후", "time-not-supplied": "시간 미정"}


def _yahoo(sym):
    d = C.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=3mo&interval=1d", headers={"User-Agent": NQ["User-Agent"]})
    r = d["chart"]["result"][0]
    from datetime import datetime, timezone
    q = r["indicators"]["quote"][0]
    return [[datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d"), q["open"][i], q["high"][i], q["low"][i], q["close"][i], q["volume"][i]]
            for i, ts in enumerate(r["timestamp"]) if q["close"][i]]


def usa(log):
    try:
        scr = C.get("https://api.nasdaq.com/api/screener/stocks?tableonly=true&limit=10000&download=true", headers=NQ)
    except Exception as e:  # noqa: BLE001
        log(f"  [안내] 나스닥 접속 실패({e}) — 미국 실적은 건너뜀")
        return []
    mc = {}
    for r in (scr.get("data") or {}).get("rows") or []:
        v = C.num(r.get("marketCap"))
        if v and v >= 10e9:
            mc[r["symbol"]] = (v, r.get("name", ""))
    today = date.today()
    out = []
    for k in range(-7, 15):
        d = today + timedelta(days=k)
        if d.weekday() >= 5:
            continue
        try:
            rows = (C.get(f"https://api.nasdaq.com/api/calendar/earnings?date={d.isoformat()}", headers=NQ).get("data") or {}).get("rows") or []
        except Exception:  # noqa: BLE001
            continue
        for r in rows:
            s = r.get("symbol")
            if s in mc:
                out.append({"date": d.isoformat(), "s": s, "name": mc[s][1][:40], "mcap": mc[s][0], "when": WHEN.get(r.get("time"), "시간 미정"),
                            "q": r.get("fiscalQuarterEnding"), "eps_f": r.get("epsForecast"), "eps": r.get("eps"),
                            "surprise": r.get("surprise"), "eps_ly": r.get("lastYearEPS")})
    past = [x for x in out if x["date"] < today.isoformat()]

    def react(x):
        try:
            b = _yahoo(x["s"])
            day = x["date"] if x["when"] != "장 마감 후" else (date.fromisoformat(x["date"]) + timedelta(days=1)).isoformat()
            x["react"] = C.reaction(b, day)
        except Exception:  # noqa: BLE001
            x["react"] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(react, past))
    log(f"  미국 실적 일정 {len(out)}건 (지난 1주 {len(past)}건)")
    return sorted(out, key=lambda x: (x["date"], -x["mcap"]))


def collect(key, password, log=print):
    kr = korea(key, password, log)
    us = usa(log)
    kq = [x for x in kr if not x["monthly"] and x.get("op") and x["op"].get("yoy") is not None]
    summary = {"n": len(kq), "op_up": sum(1 for x in kq if x["op"]["yoy"] > 0),
               "turn": sum(1 for x in kr if x.get("op") and x["op"].get("base") is not None and x["op"]["base"] < 0 < x["op"]["cur"])}
    return {"updated": C.now().isoformat(), "kr": kr, "us": us, "summary": summary}
