"""⑤ 공모주 캘린더 — 청약 일정, 공모가, 상장 뒤 수익률.

- 다트 발행공시(최근 3개월)에서 비상장 회사의 '증권신고서(지분증권)'를 찾아 공모주로 본다
- 가장 최근 문서(투자설명서 > 정정신고서 > 신고서)에서 희망·확정 공모가, 수요예측·청약·납입일,
  상장 시장, 대표 주관사, 공모 주식 수·금액을 읽는다. 읽은 문서는 state_ipo 에 쌓아 다시 받지 않음
- 상장한 뒤에는 다트 회사 정보로 종목코드를 찾아 네이버 일봉으로 첫날·현재 수익률을 붙인다
"""
import re
from datetime import date, timedelta

import common as C

D = r"(20\d\d)\s*[년.\-]\s*(\d{1,2})\s*[월.\-]\s*(\d{1,2})"


def _d(m, i=0):
    return f"{m.group(1 + i)}-{int(m.group(2 + i)):02d}-{int(m.group(3 + i)):02d}"


def parse(text):
    head = text[:60000]
    o = {}
    m = re.search(r"(?:공모희망가액|희망공모가액|공모희망가격)\s*[:：]?\s*(?:금\s*)?([\d,]+)\s*원?\s*[~∼]\s*([\d,]+)\s*원", head)
    if m:
        o["band"] = [C.num(m.group(1)), C.num(m.group(2))]
    m = re.search(r"확정\s*공모가(?:액|격)?\s*(?:은|는|:|：)?\s*(?:금\s*)?([\d,]{4,})\s*원", text)
    if m:
        o["price"] = C.num(m.group(1))
    m = re.search(r"모집\(매출\)가액\s+모집\(매출\)총액.*?보통주\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)", head)
    if m:
        o["shares"], o["offer_px"], o["amount"] = C.num(m.group(1)), C.num(m.group(3)), C.num(m.group(4))
    m = re.search(r"청약기[일간]\s*[:：]?\s*" + D + r"\s*~\s*(?:" + D + r"|(\d{1,2})\s*[월.]\s*(\d{1,2}))", head)
    if m:
        o["sub"] = [_d(m), _d(m, 3) if m.group(4) else f"{m.group(1)}-{int(m.group(7)):02d}-{int(m.group(8)):02d}"]
    else:
        m = re.search(r"청약기일\s+납입기일.*?(20\d\d)\.(\d\d)\.(\d\d)\s*~\s*(20\d\d)\.(\d\d)\.(\d\d)\s+(20\d\d)\.(\d\d)\.(\d\d)", head)
        if m:
            o["sub"] = [f"{m.group(1)}-{m.group(2)}-{m.group(3)}", f"{m.group(4)}-{m.group(5)}-{m.group(6)}"]
            o["pay"] = f"{m.group(7)}-{m.group(8)}-{m.group(9)}"
    m = re.search(r"납입기일\s*[:：]\s*" + D, head)
    if m:
        o["pay"] = _d(m)
    m = re.search(r"수요예측\s*(?:예정)?(?:일|기간)(?:은|는)?\s*[:：]?\s*" + D + r"[^~]{0,8}~\s*(?:(20\d\d)\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})", text)
    if m:
        o["demand"] = [_d(m), f"{m.group(4) or m.group(1)}-{int(m.group(5)):02d}-{int(m.group(6)):02d}"]
    m = re.search(r"(유가증권시장|코스닥시장|코넥스시장)\s*(?:신규)?\s*상장", head)
    if m:
        o["market"] = {"유가증권시장": "코스피", "코스닥시장": "코스닥", "코넥스시장": "코넥스"}[m.group(1)]
    uw = re.findall(r"대표\s+([가-힣A-Za-z&()]+증권|[가-힣A-Za-z&()]+투자증권)", head)
    if uw:
        o["uw"] = list(dict.fromkeys(uw))[:3]
    m = re.search(r"기관투자자\s*(?:수요예측\s*)?경쟁률(?:은|는)?\s*[:：]?\s*([\d,]+(?:\.\d+)?)\s*[:：]\s*1", text)
    if m:
        o["comp"] = C.num(m.group(1))
    m = re.search(r"의무보유\s*확약\s*비율(?:은|는)?\s*[:：]?\s*([\d.]+)\s*%", text)
    if m:
        o["lockup"] = C.num(m.group(1)) / 100
    return o


def collect(key, password, log=print):
    import lock
    t = C.now()
    rows = C.dart_list(key, (t - timedelta(days=88)).strftime("%Y%m%d"), t.strftime("%Y%m%d"), pblntf_ty="C")
    eq = [r for r in rows if r.get("corp_cls") == "E" and re.search(r"증권신고서\(지분증권\)|^투자설명서|\]투자설명서", r["report_nm"].replace(" ", ""))
          and "일괄" not in r["report_nm"]]
    st = lock.open_("state_ipo", password, {"docs": {}, "cos": {}}) or {"docs": {}, "cos": {}}
    by = {}
    for r in eq:
        by.setdefault(r["corp_code"], []).append(r)
    for cc, docs in by.items():
        has_sr = any("증권신고서(지분증권)" in d["report_nm"].replace(" ", "") for d in docs)
        if not has_sr:
            continue
        docs.sort(key=lambda d: d["rcept_no"])
        rank = lambda d: (2 if "투자설명서" in d["report_nm"] else 1 if "정정" in d["report_nm"] else 0, d["rcept_no"])  # noqa: E731
        best = max(docs, key=rank)
        co = st["cos"].setdefault(cc, {"corp_code": cc, "name": docs[0]["corp_name"]})
        co["first"] = min(co.get("first", "9"), docs[0]["rcept_dt"])
        co["spac"] = bool(re.search(r"기업인수목적|스팩", co["name"]))
        co["reit"] = bool(re.search(r"리츠|부동산투자회사|위탁관리", co["name"]))
        if best["rcept_no"] not in st["docs"]:
            try:
                st["docs"][best["rcept_no"]] = parse(C.dart_text(key, best["rcept_no"]))
            except Exception as e:  # noqa: BLE001
                log(f"  [경고] {co['name']} 문서 읽기 실패: {e}")
                continue
        prev = {k: v for k, v in co.items() if k in ("band", "price")}
        co.update({k: v for k, v in st["docs"][best["rcept_no"]].items() if v})
        co["doc"], co["doc_kind"] = best["rcept_no"], "투자설명서" if "투자설명서" in best["report_nm"] else "정정신고서" if "정정" in best["report_nm"] else "증권신고서"
        co["band"] = co.get("band") or prev.get("band")
        dd = best["rcept_dt"]
        co["doc_date"] = f"{dd[:4]}-{dd[4:6]}-{dd[6:]}"
        if co["doc_kind"] == "투자설명서" and not co.get("price") and co.get("offer_px") and co.get("demand")                 and co["doc_date"] > co["demand"][1]:
            co["price"] = co["offer_px"]                 # 수요예측이 끝난 뒤의 투자설명서 모집가액 = 확정 공모가
    # 상장 여부·수익률
    today = date.today().isoformat()
    for cc, co in st["cos"].items():
        sub_end = (co.get("sub") or [None, None])[1]
        if not co.get("code") and sub_end and sub_end <= today:
            try:
                info = C.dart("company.json", key, corp_code=cc)
                if (info.get("stock_code") or "").strip():
                    co["code"] = info["stock_code"].strip()
            except Exception:  # noqa: BLE001
                pass
        if co.get("code"):
            try:
                b = C.naver_bars(co["code"], 260)
            except Exception:  # noqa: BLE001
                b = []
            if b:
                px = co.get("price") or co.get("offer_px")
                co["listed"], co["open1"], co["close1"], co["last"] = b[0][0], b[0][1], b[0][4], b[-1][4]
                if len(b) >= 259:                         # 1년 넘게 상장된 종목은 상장일을 모름
                    co["listed"] = None
                if px:
                    co["ret_open"], co["ret_close1"], co["ret_now"] = (round(co["open1"] / px - 1, 4), round(co["close1"] / px - 1, 4),
                                                                       round(co["last"] / px - 1, 4))
    cut = (date.today() - timedelta(days=200)).strftime("%Y%m%d")
    st["cos"] = {k: v for k, v in st["cos"].items() if v.get("first", "0") >= cut}
    lock.seal("state_ipo", st, password)
    cos = sorted(st["cos"].values(), key=lambda c: ((c.get("sub") or ["0"])[0]), reverse=True)
    log(f"  공모주 {len(cos)}개사 (상장 {sum(1 for c in cos if c.get('listed'))})")
    return {"updated": t.isoformat(), "today": today, "items": cos}
