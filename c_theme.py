"""③ 테마 로테이션 지도 — 네이버 테마 전체의 날마다 강약·자금 쏠림, 5일·20일 흐름.

- 테마 목록(등락률·상승/하락 수)과 구성 종목(거래대금·주도주)을 받아 하루 기록을 state_theme 에 쌓는다
- 자금 비중 = 테마 종목 거래대금 / 코스피+코스닥 전 종목 거래대금, '평소' = 최근 20거래일 평균
- 처음 한 번은 backfill() 로 구성 종목 일봉에서 지난 60거래일을 계산해 채운다
"""
import math
from concurrent.futures import ThreadPoolExecutor

import common as C

KEEP = 90
SKIP = ("SPAC", "신규상장", "밸류업", "코리아 밸류업")
MIN_REP = 10e8


def theme_list():
    out = []
    for page in range(1, 6):
        try:
            g = C.get(f"https://m.stock.naver.com/api/stocks/theme?page={page}&pageSize=100", tries=1 if page > 1 else 3)
        except Exception:  # noqa: BLE001 — 마지막 쪽 다음은 404
            break
        if not g.get("groups"):
            break
        out += g["groups"]
    seen = {}
    for x in out:
        if x.get("totalCount", 0) >= 4 and not any(k in x["name"] for k in SKIP):
            seen[str(x["no"])] = x
    return list(seen.values())


def _members(no):
    try:
        return no, [m for m in C.naver_group("theme", no) if m.get("stockEndType") == "stock"]
    except Exception:  # noqa: BLE001
        return no, []


def _state(password):
    import lock
    return lock.open_("state_theme", password, {"names": {}, "days": {}, "members": {}}) or {"names": {}, "days": {}, "members": {}}


def collect(password, log=print, day=None):
    import lock
    T = theme_list()
    with ThreadPoolExecutor(max_workers=6) as ex:
        M = dict(ex.map(_members, [str(x["no"]) for x in T]))
    uni = C.naver_universe()
    mkt_tv = sum(u["tv"] for u in uni) or 1
    day = day or C.now().strftime("%Y-%m-%d")
    st = _state(password)
    today, rows = {}, []
    for x in T:
        no = str(x["no"])
        ms = M.get(no) or []
        recs = [{"code": m["itemCode"], "name": m["stockName"], "chg1": (C.num(m["fluctuationsRatio"]) or 0) / 100,
                 "tv": C.num(m.get("accumulatedTradingValueRaw")) or 0} for m in ms]
        tv = sum(r["tv"] for r in recs)
        chg = (C.num(x["changeRate"]) or 0) / 100
        st["names"][no] = x["name"]
        st["members"][no] = [r["code"] for r in recs]
        today[no] = [round(chg, 5), round(tv / mkt_tv, 6), x.get("riseCount", 0), x.get("fallCount", 0)]
        liquid = [r for r in recs if r["tv"] >= MIN_REP] or recs
        rows.append({"no": no, "name": x["name"], "n": x.get("totalCount"), "chg1": round(chg, 5), "up": x.get("riseCount", 0),
                     "down": x.get("fallCount", 0), "tv": tv, "share": round(tv / mkt_tv, 6),
                     "lead": [{k: r[k] for k in ("code", "name", "chg1")} for r in sorted(liquid, key=lambda r: -r["chg1"])[:3]],
                     "weak": [{k: r[k] for k in ("code", "name", "chg1")} for r in sorted(liquid, key=lambda r: r["chg1"])[:2]]})
    st["days"][day] = today
    st["days"] = {d: st["days"][d] for d in sorted(st["days"])[-KEEP:]}
    lock.seal("state_theme", st, password)
    return build(st, rows, day, log)


def build(st, rows, day, log=print):
    days = sorted(st["days"])
    past = [d for d in days if d < day]

    def comp(no, n):
        r = 1.0
        for d in [d for d in days if d <= day][-n:]:
            v = st["days"][d].get(no)
            if v:
                r *= 1 + v[0]
        return round(r - 1, 5)
    for r in rows:
        sh = [st["days"][d][r["no"]][1] for d in past[-20:] if r["no"] in st["days"][d]]
        r["base"] = round(sum(sh) / len(sh), 6) if len(sh) >= 5 else None
        r["ratio"] = round(r["share"] / r["base"], 2) if r["base"] else None
        r["r5"], r["r20"] = comp(r["no"], 5), comp(r["no"], 20)
        r["hist"] = [round(st["days"][d][r["no"]][0], 4) if r["no"] in st["days"][d] else None for d in days[-20:]]
    rows.sort(key=lambda r: -r["chg1"])
    # 날짜별 상위 테마 (최근 15거래일)
    timeline = []
    for d in days[-15:]:
        top = sorted(st["days"][d].items(), key=lambda kv: -kv[1][0])
        timeline.append({"date": d, "top": [[st["names"].get(k, k), round(v[0], 4)] for k, v in top[:5]],
                         "bottom": [[st["names"].get(k, k), round(v[0], 4)] for k, v in top[-3:][::-1]]})
    log(f"  테마 {len(rows)}개 · 기록 {len(days)}거래일")
    return {"updated": C.now().isoformat(), "date": day, "days": days[-20:], "rows": rows, "timeline": timeline, "hist_days": len(past)}


def backfill(password, n=60, log=print):
    """구성 종목 일봉으로 지난 n거래일 테마 기록 채우기 (처음 한 번)"""
    import lock
    T = theme_list()
    with ThreadPoolExecutor(max_workers=6) as ex:
        M = dict(ex.map(_members, [str(x["no"]) for x in T]))
    uni = C.naver_universe()
    codes = [u["code"] for u in uni]

    def bars(c):
        try:
            return c, {b[0]: b for b in C.naver_bars(c, n + 5)}
        except Exception:  # noqa: BLE001
            return c, {}
    log(f"  일봉 받는 중: {len(codes)}종목")
    with ThreadPoolExecutor(max_workers=8) as ex:
        B = dict(ex.map(bars, codes))
    alld = sorted({d for b in B.values() for d in b})[-(n + 1):]
    st = _state(password)
    for x in T:
        st["names"][str(x["no"])] = x["name"]
    for i in range(1, len(alld)):
        d, p = alld[i], alld[i - 1]
        mkt = sum(b[d][4] * b[d][5] for b in B.values() if d in b) or 1
        rec = {}
        for no, ms in M.items():
            rets, tv, up, dn = [], 0.0, 0, 0
            for m in ms:
                b = B.get(m["itemCode"]) or {}
                if d in b and p in b and b[p][4]:
                    rr = b[d][4] / b[p][4] - 1
                    rets.append(rr)
                    tv += b[d][4] * b[d][5]
                    up += rr > 0
                    dn += rr < 0
            if rets:
                rec[no] = [round(sum(rets) / len(rets), 5), round(tv / mkt, 6), up, dn]
        if d not in st["days"]:
            st["days"][d] = rec
    st["days"] = {d: st["days"][d] for d in sorted(st["days"])[-KEEP:]}
    lock.seal("state_theme", st, password)
    log(f"  테마 기록 채움: {len(alld) - 1}거래일")
