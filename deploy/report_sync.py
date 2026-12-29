"""Refresh the 2026/27 FFKM report. No writes unless --apply is passed."""

import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import psycopg2
import json
import time
import base64
import httpx
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import padding


def token(path):
    with open(path) as f:
        key = json.load(f)

    def enc(data):
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    now = int(time.time())
    url = "https://oauth2.googleapis.com/token"
    claim = dict(
        iss=key["client_email"],
        aud=url,
        scope="https://www.googleapis.com/auth/spreadsheets",
        iat=now,
        exp=now + 1800,
    )
    body = enc(b'{"alg":"RS256","typ":"JWT"}') + b"." + enc(json.dumps(claim).encode())
    sig = serialization.load_pem_private_key(key["private_key"].encode(), None).sign(
        body, padding.PKCS1v15(), hashes.SHA256()
    )
    response = httpx.post(
        url,
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": (body + b"." + enc(sig)).decode(),
        },
        timeout=20,
    )
    return response.raise_for_status().json()["access_token"]


SHEET = "1TDbbin-zdo8ikYyjnM60ErLPUaw3hhkt7FpRO-VrfHk"
URL = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET
CAL, AIR = 26121501, 26121503
EPOCH = date(1899, 12, 30)
MOSCOW = ZoneInfo("Europe/Moscow")
MONTHS = "Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь".split()
RANK = {
    "official_sports_significant": "Спорт",
    "all_russian": "Всероссийские",
    "official_physical_culture": "Физ.",
    "official_physical_culture_and_mass_sports_show": "Физ. + масс.",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def department():
    items = {}
    with httpx.Client(
        timeout=40, headers={"X-API-Token": os.environ["FFKM_ADMIN_API_TOKEN"]}
    ) as client:
        for page in range(1, 101):
            data = (
                client.get(
                    "https://departament.ffkm.ru/api/v1/integration/tournaments",
                    params={"page": page, "size": 200},
                )
                .raise_for_status()
                .json()
            )
            for item in data["items"]:
                require(item["id"] not in items, "duplicate page")
                items[item["id"]] = item
            if len(items) == data["total"]:
                break
        require(len(items) == data["total"], "incomplete calendar")
    return {
        i: x for i, x in items.items() if "2026-07-01" <= x["start_date"] < "2027-07-01"
    }


# Final protocols for 1814, 1616–1619 and the confirmed venue for 1822.
REPORT_DETAILS = {
    "1814": [
        "Турнир на призы сети комплексов «Чемпион», спортивное совершенство",
        "ЛК «Чемпион», Олонецкий",
        "Олонецкий проезд, д. 5/1А",
    ],
    "1822": [
        "II этап Открытого Кубка ФФКМ среди любителей в сезоне 2026/2027",
        "ЛД «Медведково»",
        "ул. Заповедная, 5",
    ],
    "1616 + 1618": [
        "Официальное физкультурное мероприятие «Золотая осень»\nТурнир «Золотая осень», спортивное совершенство",
        "ДС «Некрасовка»",
        "ул. Покровская, 22",
    ],
    "1617 + 1619": [
        "Официальное физкультурное мероприятие «Памяти М. В. Саная»\nТурнир «Памяти М. В. Саная», спортивное совершенство",
        "ЛЦ «Синяя птица»",
        "ул. Бестужевых, 9Б",
    ],
}


def calendar(items):
    result = {}
    for i, x in sorted(items.items()):
        if x["status"] != "active" or i == 1828:
            continue
        p = x["paired_tournament_id"]
        pair = [x]
        if p:
            y = items[p]
            require(
                y["paired_tournament_id"] == i and y["status"] == "active" and p != i,
                "pair mismatch",
            )
            require(
                all(
                    x[k] == y[k] for k in ("start_date", "end_date", "venue", "address")
                ),
                "pair details differ",
            )
            if p < i:
                continue
            pair.append(y)
        key = " + ".join(str(v["id"]) for v in pair)
        start, end = [date.fromisoformat(x[k]) for k in ("start_date", "end_date")]
        require(0 <= (end - start).days < 32, "invalid dates")
        result[key] = [
            (start - EPOCH).days,
            (end - EPOCH).days,
            "\n".join(v["title"].strip() for v in pair),
            "Физ. + спорт" if p else RANK.get(x["rank"], x["rank"]),
            x["venue"],
            x["address"] or "Уточнить",
            x["organizer"] or "",
            key,
            " / ".join(str(v["registry_number"]) for v in pair if v["registry_number"]),
            MONTHS[start.month - 1],
        ]
        if key in REPORT_DETAILS:
            result[key][2], result[key][4], result[key][5] = REPORT_DETAILS[key]
    require(len(result) >= 140, "unexpectedly small calendar")
    return result


def sessions():
    with psycopg2.connect(dbname="streaming") as conn:
        conn.set_session(readonly=True)
        with conn.cursor() as cur:
            cur.execute("""SET LOCAL TIME ZONE 'Europe/Moscow'""")
            cur.execute("""SELECT e.ffkm_admin_tournament_id,b.started_at,b.ended_at
                FROM broadcast_sessions b JOIN stream_events e ON e.id=b.stream_event_id
                WHERE b.started_at >= '2026-07-01' AND b.started_at < '2027-07-01' ORDER BY b.started_at""")
            rows = cur.fetchall()
    require(len(rows) >= 84, "missing sessions")
    return rows


def stamp(t):
    return (t.date() - EPOCH).days + round(
        (t - t.replace(hour=0, minute=0, second=0, microsecond=0)).total_seconds()
    ) / 86400


def day_values(day, intervals, today):
    if not intervals:
        return ["", "", "", "", "План" if day > today else "Нет сессии", 0, ""]
    intervals = sorted(intervals, key=lambda x: x[0])
    status = "Учтено"
    last = None
    duration = timedelta()
    labels = []
    for a, b in intervals:
        labels.append(
            a.strftime("%H:%M:%S")
            + " – "
            + (
                b.strftime("%H:%M:%S" if b.date() == day else "%d.%m %H:%M:%S")
                if b
                else "…"
            )
        )
        if not b:
            status = "Нет окончания"
            continue
        if status == "Учтено" and (b <= a or b.date() != day):
            status = "Проверить время" if b <= a else "Проверить дату"
        duration += max(timedelta(), b - max(a, last or a))
        last = max(b, last or b)
    ok = status == "Учтено"
    return [
        stamp(intervals[0][0]),
        stamp(last) if last and status != "Нет окончания" else "",
        round(duration.total_seconds()) / 86400 if ok else "",
        -(-duration // timedelta(hours=1)) if ok else "",
        status,
        len(intervals),
        "\n".join(labels),
    ]


def journal(cal, rows, today):
    days = {}
    for key, v in cal.items():
        for d in range(v[0], v[1] + 1):
            days[d, key] = []
    by_id = {int(i): key for key in cal for i in key.split(" + ")}
    unmatched = 0
    for i, a, b in rows:
        k = ((a.date() - EPOCH).days, by_id.get(i))
        if k not in days:
            unmatched += 1
            continue
        days[k].append((a, b))
    require(not unmatched, "unmatched sessions: " + str(unmatched))
    out = []
    for (d, key), intervals in sorted(days.items()):
        v = cal[key]
        fields = day_values(EPOCH + timedelta(days=d), intervals, today)
        out.append([d, v[2], *fields[:6], v[4], key, fields[-1]])
    return out


def update(sheet, row, col, values, formulas=False):
    def cell(x):
        if x is None or x == "":
            return {}
        kind = (
            "numberValue"
            if isinstance(x, (int, float))
            else "formulaValue"
            if formulas
            else "stringValue"
        )
        return {"userEnteredValue": {kind: x}}

    return {
        "updateCells": {
            "start": {"sheetId": sheet, "rowIndex": row, "columnIndex": col},
            "rows": [{"values": [cell(x) for x in line]} for line in values],
            "fields": "userEnteredValue",
        }
    }


def read(client):
    ranges = ["'Календарь 26–27'!A3:V500", "'Эфиры'!A3:K1000", "'Сводка 26–27'!A3:I14"]
    response = client.get(
        URL + "/values:batchGet",
        params={"ranges": ranges, "valueRenderOption": "UNFORMATTED_VALUE"},
    )
    return [r["values"] for r in response.raise_for_status().json()["valueRanges"]]


def norm(row, n):
    return [x if x is not None else "" for x in (row + [""] * n)[:n]]


def equivalent(a, b):
    return all(
        abs(x - y) < 1e-9
        if isinstance(x, (float, int)) and isinstance(y, (float, int))
        else x == y
        for x, y in zip(norm(a, 11), b)
    )


def _existing_calendar_rows(current, cal, items, req):
    seen = set()
    for num, row in enumerate(current, 2):
        v = norm(row, 22)
        key = v[15]
        require(key and key not in seen, "ambiguous calendar row")
        seen.add(key)
        if key == "1828" and v[6] == "Исключено" and v[17] == "Вне отчёта":
            continue
        if key not in cal:
            require(
                all(
                    items[int(i)]["status"] in ("cancelled", "superseded")
                    for i in key.split(" + ")
                )
                and not any(v[7:14]),
                "manual reconciliation required: " + str(key),
            )
            req.extend([update(CAL, num, 6, [["Снято"]]), update(CAL, num, 17, [[""]])])
            continue
        x = cal[key]
        if v[6] == "Снято":
            req.append(
                update(CAL, num, 6, [["В расчёте" if v[7] != "" else "Без расчёта"]])
            )
        if v[:6] != x[:6]:
            req.append(update(CAL, num, 0, [x[:6]]))
        extra = [new or prior for new, prior in zip(x[6:], v[14:18])]
        if v[14:18] != extra:
            req.append(update(CAL, num, 14, [extra]))
    return seen


def changes(old, cal, air, today, items):
    current, previous, _ = old
    req = []
    seen = _existing_calendar_rows(current, cal, items, req)
    n = len(current) + 2
    for key in sorted(cal.keys() - seen, key=lambda k: cal[k][0]):
        x = cal[key]
        require(
            not any(set(key.split(" + ")) & set(k.split(" + ")) for k in seen),
            "changed pairing",
        )
        req.append(
            {
                "copyPaste": {
                    "source": grid(CAL, 2, 3, 22),
                    "destination": grid(CAL, n, n + 1, 22),
                    "pasteType": "PASTE_FORMAT",
                }
            }
        )
        req.extend(
            [update(CAL, n, 0, [[*x[:6], "Без расчёта"]]), update(CAL, n, 14, [x[6:]])]
        )
        req.append(
            {
                "copyPaste": {
                    "source": dict(grid(CAL, 2, 3, 22), startColumnIndex=19),
                    "destination": dict(grid(CAL, n, n + 1, 22), startColumnIndex=19),
                    "pasteType": "PASTE_FORMULA",
                }
            }
        )
        n += 1
    require(
        n <= 500 and len(air) <= 998 and len(air) >= len(previous) * 0.95,
        "unexpected size",
    )
    for i, v in enumerate(air):
        if i >= len(previous) or not equivalent(previous[i], v):
            req.append(update(AIR, i + 2, 0, [v]))
    if len(previous) > len(air):
        req.append(
            update(AIR, len(air) + 2, 0, [[""] * 11] * (len(previous) - len(air)))
        )
    for sheet, size, cols, prior in [
        (CAL, n, 22, len(current) + 2),
        (AIR, len(air) + 2, 11, len(previous) + 2),
    ]:
        if size != prior:
            req.append(
                {"setBasicFilter": {"filter": {"range": grid(sheet, 1, size, cols)}}}
            )
    mark = datetime.now(MOSCOW).strftime("%d.%m.%Y %H:%M МСК")
    req.append(
        update(CAL, 0, 3, [["Департамент   ·   действующие мероприятия   ·   " + mark]])
    )
    req.append(
        update(AIR, 0, 2, [[mark + "    /    Учтены закрытые сессии в пределах дня"]])
    )
    return req


def grid(sheet, a, b, k):
    return dict(
        sheetId=sheet,
        startRowIndex=a,
        endRowIndex=b,
        startColumnIndex=0,
        endColumnIndex=k,
    )


def main():
    today = datetime.now(MOSCOW).date()
    require(today <= date(2027, 7, 1), "season ended")
    items = department()
    cal = calendar(items)
    rows = [row for row in sessions() if row[0] != 1828]
    air = journal(cal, rows, today)
    secret = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "report-google.json"
    with httpx.Client(
        timeout=60, headers={"Authorization": "Bearer " + token(secret)}
    ) as client:
        old = read(client)
        # Preserve the hidden, excluded journal row without shifting its neighbours.
        for index, line in enumerate(old[1]):
            if len(line) > 9 and line[9] == "1828":
                require(
                    line[6] == "Исключено" and line[7] == 0 and index <= len(air),
                    "excluded row changed",
                )
                air.insert(index, norm(line, 11))
        req = changes(old, cal, air, today, items)
        print(
            "calendar",
            len(cal),
            "sessions",
            len(rows),
            "days",
            len(air),
            "requests",
            len(req),
            flush=True,
        )
        if "--apply" not in sys.argv:
            return
        require(read(client) == old, "concurrent sheet edit")
        client.post(URL + ":batchUpdate", json={"requests": req}).raise_for_status()
        result = read(client)
        require(
            all(equivalent(a, b) for a, b in zip(result[1], air)), "journal mismatch"
        )
        require(
            len(result[1]) == len(air) and sum(x[7] for x in result[1]) == len(rows),
            "day count",
        )
        require(
            not any(
                str(x).startswith(("#REF!", "#VALUE!", "#N/A", "#ERROR!"))
                for table in result
                for row in table
                for x in row
            ),
            "formula error",
        )
        require(
            [norm(x, 19)[7:14] for x in result[0][: len(old[0])]]
            == [norm(x, 19)[7:14] for x in old[0]],
            "financial change",
        )
        print("verified")


if __name__ == "__main__":
    main()
