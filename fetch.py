"""국방부 공개 식단을 받아 앱이 읽는 파일로 저장해요. (GitHub가 날마다 저절로 실행)

m/2026-12.json  그 달의 모든 식단 (오늘 메뉴로 내 식단 찾기)
u/9548.json     식단 한 곳의 이번 달·다음 달 (고른 다음 날마다 보기)
index.json      있는 달과 받은 날짜
출처: 국방부 공공데이터(opendata.mnd.go.kr), 공공누리 제3유형. 메뉴 글자는 바꾸지 않음
"""
import datetime as dt
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

SITE = "https://opendata.mnd.go.kr/openinf/sheetexec.jsp"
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
PAIR = re.compile(r'(\w+):"((?:[^"\\]|\\.)*)"')


def parse(text):
    """{TOTAL:2, DATA:[{RN:"1",dates:"..."}]} 모양을 읽음"""
    total = re.search(r"TOTAL:(\d+)", text)
    if not total:
        raise ValueError("모르는 응답")
    rows, row = [], None
    for key, value in PAIR.findall(text):
        if key == "RN":
            row = {}
            rows.append(row)
        elif row is not None:
            row[key] = re.sub(r"\\(.)", r"\1", value).strip()
    return int(total.group(1)), rows


def ask(num, name, month, page):
    body = urllib.parse.urlencode({
        "ibpage": page, "onepagerow": 100, "infId": f"OA-{num}",
        "dsId": f"TB_MNDT_DATEBYMLSVC_{name}", "strWhere": "",
        "filterCol": "dates", "txtFilter": month,
    }).encode()
    last = None
    for wait in (0, 5, 20):
        time.sleep(wait)
        try:
            req = urllib.request.Request(
                f"{SITE}?ibpage={page}", body,
                {"User-Agent": "milyday-meal (once a day)"})
            with urllib.request.urlopen(req, timeout=40) as res:
                return parse(res.read().decode("utf-8", "replace"))
        except Exception as e:  # 잠깐 끊긴 것이면 다시
            last = e
    raise last


def month_of(num, name, month):
    """{'2026-12-23': [[아침], [점심], [저녁], [증식], '열량']}"""
    rows, page = [], 1
    while True:
        total, got = ask(num, name, month, page)
        rows += got
        if len(rows) >= total or not got or page >= 30:
            break
        page += 1
        time.sleep(0.3)
    days = {}
    for r in rows:
        d = r.get("dates", "")[:10]
        if not d.startswith(month):
            continue
        day = days.setdefault(d, [[], [], [], [], ""])
        for i, m in enumerate(MEALS):
            # 같은 줄이 두 번 올라온 자료가 있어서 한 번만
            if r.get(m) and r[m] not in day[i]:
                day[i].append(r[m])
        day[4] = r.get("sum_cal") or day[4]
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
    changed, failed = False, 0
    all_months = {}
    for month in months:
        path = OUT / "m" / f"{month}.json"
        old = json.loads(path.read_text("utf-8")) if path.exists() else {}
        new = {}
        for num, name in SETS.items():
            try:
                days = month_of(num, name, month)
            except Exception as e:
                failed += 1
                print(f"{num} {month} 실패: {e}")
                days = {}
            # 못 받았거나 갑자기 비었으면 전에 받은 것을 그대로
            days = days or old.get(str(num), {})
            if days:
                new[str(num)] = days
            time.sleep(0.3)
        print(f"{month}: {len(new)}곳")
        all_months[month] = new
        if new:
            changed |= save(path, new)
    if failed > len(SETS):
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
