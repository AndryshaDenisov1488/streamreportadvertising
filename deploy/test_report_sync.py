from datetime import date, datetime
from report_sync import day_values, equivalent

DAY = date(2026, 12, 15)


def at(h, m=0):
    return datetime(2026, 12, 15, h, m)


def test_overlap_gap_and_single_rounding():
    values = day_values(
        DAY, [(at(9), at(10)), (at(9, 30), at(10, 30)), (at(11), at(11, 30))], DAY
    )
    assert values[2:6] == [2 / 24, 2, "Учтено", 3]
    assert day_values(DAY, [(at(9), at(10, 1))], DAY)[3] == 2


def test_invalid_and_missing():
    for end, status in [
        (None, "Нет окончания"),
        (at(8), "Проверить время"),
        (datetime(2026, 12, 16, 8), "Проверить дату"),
    ]:
        assert day_values(DAY, [(at(9), end)], DAY)[2:5] == ["", "", status]
    assert day_values(DAY, [], DAY)[4] == "Нет сессии"
    assert day_values(DAY, [], date(2026, 12, 14))[4] == "План"


def test_timestamp_precision():
    assert equivalent([46249.55208333333], [46249.552083333336])
    assert not equivalent([46249.55208333333], [46249.552095])


def test_round_each_broadcast_day():
    days = [day_values(DAY, [(at(9), at(16, 30))], DAY) for _ in range(2)]
    assert sum(day[3] for day in days) == 16


def test_report_scope():
    from report_sync import calendar

    data = {
        n: dict(
            id=n,
            status="active",
            paired_tournament_id=None,
            start_date="2026-12-19",
            end_date="2026-12-19",
            title="test",
            rank="other",
            venue="test",
            address="",
            organizer="",
            registry_number="",
        )
        for n in range(1650, 1830)
    }
    result = calendar(data)
    assert "1828" not in result and "1829" in result
    assert result["1822"][5] == "ул. Заповедная, 5"
    assert "Чемпион" in result["1814"][2]


def test_separate_dates_in_journal():
    from report_sync import EPOCH, journal
    from datetime import timedelta

    n = (DAY - EPOCH).days
    tomorrow = timedelta(days=1)
    result = journal(
        {"123": [n, n + 1, "Tournament", "Sport", "Arena"]},
        [(123, at(9), at(16, 30)), (123, at(9) + tomorrow, at(16, 30) + tomorrow)],
        DAY + tomorrow,
    )
    assert [row[5] for row in result] == [8, 8]
