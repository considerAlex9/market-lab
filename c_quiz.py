"""⑥ 차트 감각 훈련장 — 실제 과거 차트를 이름·날짜를 가린 채 보여 주고 '다음 20거래일 오를까, 내릴까' 맞히기.

- 시가총액 상위 300종목 중 무작위로 고르고, 지난 약 3년 중 무작위 시점의 120거래일 차트를 문제로 낸다
- 정답(20거래일 뒤 수익률, 그 사이 최고·최저)과 그 시점의 기술적 상태(이동평균 위치·RSI·20일 수익률)를 함께 저장
- 가격은 문제 첫날 종가 = 100 으로 바꿔서 종목을 알아보기 어렵게 함. 일주일에 한 번 새로 만듦
"""
import random
from concurrent.futures import ThreadPoolExecutor

import common as C

N, WIN, AHEAD = 120, 120, 20


def _sma(c, n, i):
    return sum(c[i - n + 1:i + 1]) / n if i >= n - 1 else None


def _rsi(c, i, n=14):
    if i < n:
        return None
    g = l = 0.0
    for k in range(i - n + 1, i + 1):
        d = c[k] - c[k - 1]
        g, l = g + max(d, 0), l + max(-d, 0)
    return 100.0 if l == 0 else round(100 - 100 / (1 + g / l), 1)


def collect(log=print, seed=None):
    uni = [u for u in C.naver_universe() if not u["halted"]]
    uni.sort(key=lambda u: -u["mcap"])
    pool = uni[:300]
    rnd = random.Random(seed or C.now().strftime("%G-%V"))      # 같은 주에는 같은 문제
    pick = rnd.sample(pool, min(len(pool), 160))

    def bars(u):
        try:
            return u, C.naver_bars(u["code"], 760)
        except Exception:  # noqa: BLE001
            return u, []
    with ThreadPoolExecutor(max_workers=8) as ex:
        got = list(ex.map(bars, pick))
    qs = []
    for u, b in got:
        if len(b) < 260 + WIN + AHEAD:
            continue
        c = [x[4] for x in b]
        i = rnd.randint(200 + WIN, len(b) - AHEAD - 1)            # 문제의 마지막 날 (200일선 계산 여유)
        lo, base = i - WIN + 1, c[i - WIN + 1]
        f = lambda v: round(v / base * 100, 2)                    # noqa: E731
        win = [[f(x[1]), f(x[2]), f(x[3]), f(x[4]), int(x[5])] for x in b[lo:i + 1]]
        fut = [[f(x[1]), f(x[2]), f(x[3]), f(x[4])] for x in b[i + 1:i + 1 + AHEAD]]
        ret = c[i + AHEAD] / c[i] - 1
        mx, mn = max(x[2] for x in b[i + 1:i + 1 + AHEAD]) / c[i] - 1, min(x[3] for x in b[i + 1:i + 1 + AHEAD]) / c[i] - 1
        ma = {n: _sma(c, n, i) for n in (20, 60, 120, 200)}
        qs.append({"id": len(qs) + 1, "bars": win, "future": fut,
                   "ma": {str(n): [round(_sma(c, n, k) / base * 100, 2) if _sma(c, n, k) else None for k in range(lo, i + 1)] for n in (20, 60)},
                   "ans": {"ret": round(ret, 4), "max": round(mx, 4), "min": round(mn, 4)},
                   "state": {"above": {str(n): (c[i] > v) if v else None for n, v in ma.items()},
                             "rsi": _rsi(c, i), "r20": round(c[i] / c[i - 20] - 1, 4), "r60": round(c[i] / c[i - 60] - 1, 4),
                             "vol": round(b[i][5] / (sum(x[5] for x in b[i - 20:i]) / 20), 2) if sum(x[5] for x in b[i - 20:i]) else None},
                   "reveal": {"name": u["name"], "code": u["code"], "date": b[i][0], "end": b[i + AHEAD][0]}})
        if len(qs) >= N:
            break
    up = sum(1 for q in qs if q["ans"]["ret"] > 0)
    log(f"  차트 문제 {len(qs)}개 (오른 문제 {up}개)")
    return {"updated": C.now().isoformat(), "ahead": AHEAD, "items": qs}
