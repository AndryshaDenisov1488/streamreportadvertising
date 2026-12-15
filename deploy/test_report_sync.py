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
