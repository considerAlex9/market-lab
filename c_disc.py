"""① 공시 레이더 — 코스피·코스닥 전 종목의 중요 공시 + 공시 뒤 주가 반응 + 분류별 통계.

- 다트 공시 목록(회사 지정 없이, 최근 DAYS일)에서 상장사 공시만 골라 제목으로 분류
- 중요 분류만 네이버 일봉으로 반응을 붙임: 공시일 등락(d0), 1·3·5거래일 뒤 누적(d1·d3·d5)
- 반응 기록은 state_disc 에 180일 쌓아 '이런 공시가 나면 평균 몇 %' 통계를 만든다
"""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import common as C

DAYS = 14
KEEP = 180
CATEGORIES = [
    ("거래정지·관리", ["매매거래정지", "거래정지", "관리종목", "상장폐지", "상장적격성", "불성실공시", "감사의견"]),
    ("유상증자·CB", ["유상증자", "전환사채", "신주인수권부사채", "교환사채", "조건부자본증권", "주식관련사채"]),
    ("무상증자·감자", ["무상증자", "감자"]),
    ("실적", ["잠정", "영업실적", "매출액또는손익구조", "손익구조"]),
    ("수주·공급계약", ["공급계약", "판매ㆍ공급", "수주"]),
    ("최대주주·경영권", ["최대주주변경", "경영권", "공개매수"]),
    ("자사주", ["자기주식취득", "자기주식처분", "주식소각", "자기주식소각"]),
    ("배당", ["현금ㆍ현물배당", "배당"]),
    ("합병·분할·M&A", ["합병", "분할", "영업양수", "영업양도", "자산양수", "자산양도", "타법인주식", "주식교환"]),
    ("소송·제재", ["소송", "횡령", "배임", "제재", "벌금"]),
    ("투자·시설", ["신규시설투자", "유형자산취득", "투자판단관련주요경영사항", "기타경영사항", "장래사업"]),
    ("조회공시", ["조회공시", "풍문또는보도"]),
]
IMPORTANT = {c for c, _ in CATEGORIES}


def classify(title):
    t = title.replace(" ", "")
    for cat, words in CATEGORIES:
        if any(w in t for w in words):
            return cat
    return None


def collect(key, password, days=DAYS, log=print):
    import lock
    t = C.now()
    bgn = (t - timedelta(days=days)).strftime("%Y%m%d")
    rows = C.dart_list(key, bgn, t.strftime("%Y%m%d"))
    log(f"  다트 공시 {len(rows)}건 (최근 {days}일)")
    uni = {u["code"]: u for u in C.naver_universe()}
    items = []
    for r in rows:
        code = r.get("stock_code") or ""
        if r.get("corp_cls") not in ("Y", "K") or code not in uni:
            continue
        title = re.sub(r"\s+", " ", r["report_nm"]).strip()
        cat = classify(title)
        if not cat or title.startswith("[기재정정]") and cat not in ("실적", "수주·공급계약"):
            continue
        d = r["rcept_dt"]
        items.append({"date": f"{d[:4]}-{d[4:6]}-{d[6:]}", "code": code, "name": uni[code]["name"], "market": uni[code]["market"],
                      "mcap": uni[code]["mcap"], "cat": cat, "title": title, "rcept_no": r["rcept_no"],
                      "fix": title.startswith("[")})
    codes = sorted({x["code"] for x in items})

    def bars(c):
        try:
            return c, C.naver_bars(c, max(40, days + 20))
        except Exception:  # noqa: BLE001
            return c, []
    with ThreadPoolExecutor(max_workers=8) as ex:
        B = dict(ex.map(bars, codes))
    for x in items:
        x["react"] = C.reaction(B.get(x["code"]) or [], x["date"])
    items.sort(key=lambda x: x["rcept_no"], reverse=True)

    # 반응 기록 → 분류별 통계
    hist = lock.open_("state_disc", password, {}) or {}
    for x in items:
        if x["react"]:
            hist[x["rcept_no"]] = {"date": x["date"], "cat": x["cat"], **x["react"]}
    cut = (t - timedelta(days=KEEP)).strftime("%Y-%m-%d")
    hist = {k: v for k, v in hist.items() if v["date"] >= cut}
    lock.seal("state_disc", hist, password)
    stats = []
    for cat, _ in CATEGORIES:
        hs = [h for h in hist.values() if h["cat"] == cat]
        d5 = [h["d5"] for h in hs if "d5" in h]
        d0 = [h["d0"] for h in hs if "d0" in h]
        if not hs:
            continue
        stats.append({"cat": cat, "n": len(hs), "n5": len(d5),
                      "d0": round(sum(d0) / len(d0), 4) if d0 else None,
                      "d5": round(sum(d5) / len(d5), 4) if d5 else None,
                      "win5": round(sum(1 for v in d5 if v > 0) / len(d5), 3) if d5 else None,
                      "med5": round(sorted(d5)[len(d5) // 2], 4) if d5 else None})
    log(f"  중요 공시 {len(items)}건 · 통계 기록 {len(hist)}건")
    return {"updated": t.isoformat(), "days": days, "items": items, "stats": stats,
            "hist_from": min((v["date"] for v in hist.values()), default=None)}
