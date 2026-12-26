"""국방부 공개 식단을 받아 앱이 읽는 파일로 저장해요. (GitHub가 날마다 저절로 실행)

m/2026-12.json  그 달의 모든 식단 (오늘 메뉴로 내 식단 찾기)
u/9548.json     식단 한 곳의 이번 달·다음 달 (고른 다음 날마다 보기)
index.json      있는 달과 받은 날짜
출처: 국방부 공공데이터(opendata.mnd.go.kr), 공공누리 제3유형. 메뉴 글자는 바꾸지 않음
"""
import collections
import datetime as dt
import http.client
import json
import os
import pathlib
import re
import sys
import time

SITE = "openapi.mnd.go.kr"
KEY = os.environ.get("MND_KEY", "").strip()
# 공개 데이터 번호: 자료 이름 끝부분
SETS = {
    9547: "ATC", 9548: "1691", 9549: "2171", 9550: "3296", 9551: "3389",
    9552: "5021", 9553: "5322", 9554: "6176", 9555: "6282", 9556: "6335",
    9557: "7369", 9558: "7652", 9559: "8623", 9560: "8902", 9561: "9030",
    9562: "7162", 9563: "5397", 9564: "3007", 9565: "2621", 9566: "3182",
    9567: "2291", 9568: "1575", 9579: "6685", 9580: "5861", 9582: "1570",
    9584: "7296", 9585: "1862", 9596: "1968", 9597: "2136",
}
MEALS = ("brst", "lunc", "dinr", "adspcfd")  # 아침 점심 저녁 증식
OUT = pathlib.Path(__file__).resolve().parent


conn = None
slow = collections.Counter()  # 다시 요청한 까닭


def get(path):
    """한 번 접속하면 그대로 이어서 받기 (새로 접속할 때 가끔 멈춤)"""
    global conn
    where = "연결"
    try:
        if conn is None:
            conn = http.client.HTTPSConnection(SITE, timeout=4)
            conn.connect()
            conn.sock.settimeout(25)
        where = "받기"
        conn.request("GET", path, headers={"User-Agent": "milyday-meal/1.0"})
        res = conn.getresponse()
        body = res.read()
        if res.status != 200:
            raise ValueError(f"HTTP {res.status}")
        return json.loads(body.decode("utf-8", "replace"))
    except Exception as e:
        slow[f"{where} {type(e).__name__}"] += 1
        if conn:
            conn.close()
        conn = None
        raise


def ask(name, start, end):
    """공식 OpenAPI로 받기, 한 번에 1000줄까지 (인증키는 GitHub의 Secrets에만 둠)"""
    svc = f"DS_TB_MNDT_DATEBYMLSVC_{name}"
    last = "?"
    for wait in (0, 1, 1, 2, 2, 5, 10, 20):
        time.sleep(wait)
        try:
            got = get(f"/{KEY}/json/{svc}/{start}/{end}/")
            if svc not in got:  # 자료 없음, 키 오류 등
                raise ValueError(got.get("RESULT", {}).get("CODE", "모르는 응답"))
            return got[svc]["list_total_count"], got[svc]["row"]
        except Exception as e:  # 주소에 인증키가 있어서 오류 내용은 짧게만 남김
            last = str(e) if isinstance(e, ValueError) else type(e).__name__
    raise RuntimeError(last.replace(KEY, "***")[:80])


def rows_of(name):
    """날짜순이 아닌 자료도 있어서 끝까지 다 받기"""
    rows, total = [], 1
    while len(rows) < total and len(rows) < 30000:
        total, got = ask(name, len(rows) + 1, len(rows) + 1000)
        if not got:
            break
        rows += got
        time.sleep(0.3)
    return rows


def kcal(text):
    """'107.87kcal' → 107.87. 비어 있거나 숫자가 없으면 None"""
    m = re.search(r"\d+(?:\.\d+)?", str(text or "").replace(",", ""))
    return float(m.group()) if m else None


def month_of(rows, month):
    """{'2026-12-23': [[아침], [점심], [저녁], [증식], '하루 열량', [끼니별 열량]]}

    끼니별 열량은 메뉴 열량을 더한 값. 열량이 안 적힌 메뉴가 있으면 0 (앱에서 안 보여 줌)
    """
    days = {}
    for r in rows:
        d = (r.get("dates") or "")[:10]
        if not d.startswith(month):
            continue
        day = days.setdefault(d, [[], [], [], [], "", [0, 0, 0, 0]])
        for i, m in enumerate(MEALS):
            # 같은 줄이 두 번 올라온 자료가 있어서 한 번만
            menu = (r.get(m) or "").strip()
            if menu and menu not in day[i]:
                day[i].append(menu)
                cal = kcal(r.get(m + "_cal"))
                if cal is None or day[5][i] is None:
                    day[5][i] = None  # 모르는 메뉴가 하나라도 있으면
                else:
                    day[5][i] += cal
        day[4] = r.get("sum_cal") or day[4]
    for day in days.values():
        day[5] = [round(x or 0) for x in day[5]]
    # 메뉴가 거의 없는 날(밥만 있는 등)은 뺌
    return {d: v for d, v in sorted(days.items())
            if sum(len(x) for x in v[:4]) >= 4}


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if path.exists() and path.read_text("utf-8") == text:
        return False
    path.write_text(text, "utf-8")
    return True


def main():
    today = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date()
    nxt = (today.replace(day=1) + dt.timedelta(days=32)).strftime("%Y-%m")
    months = [today.strftime("%Y-%m"), nxt]
    if not KEY:
        sys.exit("인증키(MND_KEY)가 없어요. 저장소 Settings > Secrets에 넣어 주세요")
    raw, failed = {}, 0
    for num, name in SETS.items():
        try:
            t = time.time()
            raw[num] = rows_of(name)
            n = sum((r.get("dates") or "")[:7] in months for r in raw[num])
            print(f"{num} {len(raw[num])}줄 중 {n}줄 {time.time() - t:.0f}초",
                  dict(slow) or "", flush=True)
            slow.clear()
        except Exception as e:
            failed += 1
            print(f"{num} 실패: {e}", flush=True)
            if failed >= 5 and not raw:
                sys.exit("하나도 못 받아서 멈춤 (전에 받은 파일은 그대로)")
    changed = False
    all_months = {}
    for month in months:
        path = OUT / "m" / f"{month}.json"
        old = json.loads(path.read_text("utf-8")) if path.exists() else {}
        new = {}
        for num in SETS:
            days = month_of(raw.get(num, []), month)
            # 못 받았거나 갑자기 비었으면 전에 받은 것을 그대로
            days = days or old.get(str(num), {})
            if days:
                new[str(num)] = days
        print(f"{month}: {len(new)}곳")
        all_months[month] = new
        if new:
            changed |= save(path, new)
    if failed * 2 > len(SETS):
        sys.exit("절반 넘게 못 받아서 멈춤 (전에 받은 파일은 그대로)")
    ids = {i for m in all_months.values() for i in m}
    for i in sorted(ids):
        days = {}
        for m in months:
            days |= all_months[m].get(i, {})
        changed |= save(OUT / "u" / f"{i}.json", days)
    # 지난 달 파일 정리
    for p in (OUT / "m").glob("*.json"):
        if p.stem < months[0]:
            p.unlink()
            changed = True
    if changed:
        save(OUT / "index.json", {
            "updated": today.isoformat(),
            "months": {m: len(v) for m, v in all_months.items() if v},
            "source": "국방부 공공데이터 (공공누리 제3유형)",
        })


if __name__ == "__main__":
    main()
