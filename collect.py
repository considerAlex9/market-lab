"""수집 → 암호화 저장. 사용법:
  python collect.py auto            지금 시각(한국)에 맞는 묶음만 (자동 실행용)
  python collect.py all             전부
  python collect.py disc theme      고른 것만 (disc earn theme ipo quiz macro)
  python collect.py backfill        처음 한 번: 테마 60거래일 · 공시 반응 3개월 기록 채우기

결과는 enc/<묶음>.json (비밀번호로 암호화) 과 enc/manifest.json (갱신 시각만) 에 저장된다.
"""
import json
import sys
import time
import traceback

import common as C
import lock

SECTIONS = ("macro", "disc", "earn", "theme", "ipo", "quiz")


def auto():
    t = C.now()
    hm, wd = t.hour * 60 + t.minute, t.weekday()
    if wd >= 5:
        return ["quiz", "macro"] if wd == 6 else ["macro"]
    if hm < 9 * 60 + 30:
        return ["macro", "disc", "earn", "ipo"]
    if hm < 15 * 60 + 40:
        return ["macro", "disc"]
    if hm < 18 * 60:
        return ["macro", "disc", "earn", "theme", "ipo"]
    return ["disc", "earn"]


def run(name, e):
    pw, key = e["SITE_PASSWORD"], e.get("DART_API_KEY")
    if name == "macro":
        import c_macro
        return c_macro.collect(e)
    if name == "disc":
        import c_disc
        return c_disc.collect(key, pw)
    if name == "earn":
        import c_earn
        return c_earn.collect(key, pw)
    if name == "theme":
        import c_theme
        return c_theme.collect(pw)
    if name == "ipo":
        import c_ipo
        return c_ipo.collect(key, pw)
    if name == "quiz":
        import c_quiz
        return c_quiz.collect()
    raise ValueError(name)


def main(args):
    e = C.env()
    if not e.get("SITE_PASSWORD"):
        sys.exit("[안내] SITE_PASSWORD(사이트 비밀번호)가 없어요. .env 또는 깃허브 비밀 보관함에 넣어 주세요.")
    if args[:1] == ["backfill"]:
        import c_disc
        import c_theme
        c_theme.backfill(e["SITE_PASSWORD"])
        args = ["all"]
        days = 88
    else:
        days = None
    names = list(SECTIONS) if args[:1] == ["all"] else auto() if args[:1] in (["auto"], []) else [a for a in args if a in SECTIONS]
    man_p = lock.ENC / "manifest.json"
    man = json.loads(man_p.read_text(encoding="utf-8")) if man_p.exists() else {"sections": {}}
    print(f"[{C.now():%Y-%m-%d %H:%M}] 수집: {', '.join(names)}")
    for n in names:
        t0 = time.time()
        try:
            if n == "disc" and days:
                import c_disc
                d = c_disc.collect(e["DART_API_KEY"], e["SITE_PASSWORD"], days=days)
            else:
                d = run(n, e)
            C.save(n, d)
            lock.seal(n, d, e["SITE_PASSWORD"])
            man["sections"][n] = C.now().isoformat()
            print(f"  ✓ {n} {time.time() - t0:.0f}초")
        except Exception as ex:  # noqa: BLE001 — 한 묶음이 실패해도 나머지는 계속
            print(f"  ✗ {n} 실패: {type(ex).__name__} {ex}")
            traceback.print_exc(limit=2)
    man["updated"] = C.now().isoformat()
    lock.salt()
    man_p.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
