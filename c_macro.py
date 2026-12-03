"""⑦ 매크로 계기판 — 금리·환율·달러·유가·구리/금·변동성·지수 + 외국인 수급 → 신호등과 국면 판단.

야후 일봉(키 없이) · 한국투자증권(국고채 금리, 시장별 외국인 순매수). 신호는 단순한 규칙이며 매매 권유가 아님.
"""
import urllib.parse
from datetime import datetime, timedelta, timezone

import common as C

SERIES = [  # (기호, 이름, 묶음, 단위)
    ("^KS11", "코스피", "주식", ""), ("^KQ11", "코스닥", "주식", ""), ("^GSPC", "S&P 500", "주식", ""), ("^SOX", "필라델피아 반도체", "주식", ""),
    ("^VIX", "VIX 변동성", "위험", ""), ("KRW=X", "원/달러", "환율", "원"), ("DX-Y.NYB", "달러 인덱스", "환율", ""),
    ("^TNX", "미 국채 10년", "금리", "%"), ("^IRX", "미 국채 3개월", "금리", "%"), ("^FVX", "미 국채 5년", "금리", "%"),
    ("CL=F", "WTI 유가", "원자재", "$"), ("GC=F", "금", "원자재", "$"), ("HG=F", "구리", "원자재", "$"), ("BTC-USD", "비트코인", "위험", "$"),
]


def yahoo(sym, rng="2y"):
    enc = urllib.parse.quote(sym, safe="")
    last = None
    for host in ("query1", "query2"):
        try:
            d = C.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{enc}?range={rng}&interval=1d")["chart"]["result"][0]
            tz = timezone(timedelta(seconds=d["meta"].get("gmtoffset", 0)))
            cl = d["indicators"]["quote"][0]["close"]
            return [[datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d"), round(c, 4)] for t, c in zip(d["timestamp"], cl) if c is not None]
        except Exception as e:  # noqa: BLE001
            last = e
    raise last


def _chg(s, n):
    return s[-1][1] / s[-1 - n][1] - 1 if len(s) > n and s[-1 - n][1] else None


def _sma(s, n):
    return sum(v for _, v in s[-n:]) / n if len(s) >= n else None


def light(level, label, value, why):
    return {"level": level, "label": label, "value": value, "why": why}


def collect(env, log=print):
    out, S = [], {}
    for sym, name, grp, unit in SERIES:
        try:
            s = yahoo(sym)
        except Exception as e:  # noqa: BLE001
            log(f"  [경고] {name} 실패: {e}")
            continue
        S[sym] = s
        out.append({"s": sym, "name": name, "group": grp, "unit": unit, "last": s[-1][1], "date": s[-1][0],
                    "chg1": _chg(s, 1), "chg20": _chg(s, 20), "chg60": _chg(s, 60), "series": s[-260:]})
    # 한국투자증권: 국고채 금리 · 외국인 순매수
    kr_rates, flows = {}, []
    if env.get("KIS_APP_KEY"):
        try:
            import kis as K
            k = K.KIS(env["KIS_APP_KEY"], env["KIS_APP_SECRET"])
            kr_rates = {n: v for n, v in k.rates().items() if "국고채" in n or "CD" in n or "회사채" in n}
            for r in k.market_investor("KSP", C.now().strftime("%Y%m%d")):
                flows.append([r["stck_bsop_date"], round((C.num(r["frgn_ntby_tr_pbmn"]) or 0) / 100),
                              round((C.num(r["orgn_ntby_tr_pbmn"]) or 0) / 100)])
            flows.sort()
        except Exception as e:  # noqa: BLE001
            log(f"  [경고] 한국투자증권 실패: {e}")

    L = []
    if "^TNX" in S and "^IRX" in S:
        sp = S["^TNX"][-1][1] - S["^IRX"][-1][1]
        L.append(light("bad" if sp < 0 else "mid" if sp < 0.5 else "good", "미 장단기 금리차 (10년−3개월)", f"{sp:+.2f}%p",
                       "역전(0 아래)은 경기 둔화 신호로 많이 쓰여요" if sp < 0 else "정상 구간이에요"))
    if "^VIX" in S:
        v = S["^VIX"][-1][1]
        L.append(light("good" if v < 16 else "mid" if v < 25 else "bad", "VIX 변동성", f"{v:.1f}",
                       "16 아래는 안정, 25 위는 불안 구간"))
    if "DX-Y.NYB" in S:
        c = _chg(S["DX-Y.NYB"], 20)
        L.append(light("bad" if c > 0.02 else "good" if c < -0.01 else "mid", "달러 인덱스 20일", f"{c * 100:+.1f}%",
                       "달러 강세는 신흥국 증시에 부담"))
    if "KRW=X" in S:
        c = _chg(S["KRW=X"], 20)
        L.append(light("bad" if c > 0.02 else "good" if c < -0.01 else "mid", "원/달러 20일", f"{c * 100:+.1f}%",
                       "원화 약세가 빠르면 외국인 매도 압력"))
    if "^KS11" in S:
        s = S["^KS11"]
        m = _sma(s, 200)
        L.append(light("good" if s[-1][1] > m else "bad", "코스피 200일선", f"{(s[-1][1] / m - 1) * 100:+.1f}%",
                       "장기 추세 위·아래"))
    if "HG=F" in S and "GC=F" in S:
        g, h = dict(S["GC=F"]), S["HG=F"]
        ratio = [(d, v / g[d]) for d, v in h if d in g and g[d]]
        if len(ratio) > 61:
            c = ratio[-1][1] / ratio[-61][1] - 1
            L.append(light("good" if c > 0.03 else "bad" if c < -0.03 else "mid", "구리/금 비율 60일", f"{c * 100:+.1f}%",
                           "경기 기대가 커지면 구리가 금보다 강해요"))
    if "CL=F" in S:
        c = _chg(S["CL=F"], 20)
        L.append(light("bad" if c > 0.15 else "mid" if c > 0.05 else "good", "WTI 유가 20일", f"{c * 100:+.1f}%",
                       "급등은 물가·금리 부담"))
    if len(flows) >= 5:
        f20 = sum(x[1] for x in flows[-20:])
        L.append(light("good" if f20 > 0 else "bad", f"외국인 코스피 순매수 {min(20, len(flows))}일", f"{f20:+,}억",
                       "외국인 수급 방향"))
    score = sum(1 if x["level"] == "good" else -1 if x["level"] == "bad" else 0 for x in L)
    regime = "위험 선호" if score >= 2 else "위험 회피" if score <= -2 else "중립"
    log(f"  매크로 {len(out)}개 · 신호 {len(L)}개 → {regime} ({score:+d})")
    return {"updated": C.now().isoformat(), "series": out, "lights": L, "score": score, "regime": regime,
            "kr_rates": kr_rates, "flows": flows[-30:]}
