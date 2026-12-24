"""docs/jobs.md repeats the job tables. A changed value must be changed there as well."""
from pathlib import Path
import re

from idoly_local import activity_tables as tables

PAGE = (Path(__file__).resolve().parents[1] / "docs/jobs.md").read_text(encoding="utf-8")
SOURCES = {"공식": tables.CAPTURED, "전달": tables.REPORTED, "로컬": tables.LOCAL}
LAST = {"act-fan-01": 40, "act-fan-02": 38, "act-fan-03": 35}


def cells(line):
    return [cell.strip() for cell in line.strip("| ").split("|")]


def numbers(text):
    return [float(number.replace(",", "")) for number in re.findall(r"[0-9][0-9,.]*", text)]


def test_the_page_repeats_every_refresh():
    found = []
    for job, minutes in (("act-ref-01", "120"), ("act-ref-02", "480")):
        table = PAGE.split(f"({minutes}분) |")[1].split("\n\n")[0].splitlines()[2:]
        for level, line in enumerate(table, 1):
            name, _area, coins, stamina, source = cells(line)
            row = tables.REFRESH[job, level]
            assert (row.minutes, row.coins, row.stamina, row.source) == (
                int(minutes), *numbers(coins), *numbers(stamina), SOURCES[source])
            assert name.split(maxsplit=1)[1] in {place.name.ko for place in tables.PLACES.values()}
            found.append((job, level))
    assert found == list(tables.REFRESH)


def test_the_page_repeats_the_shown_fan_events():
    lines = re.findall(r"^\| (act-fan-0[123]) (\d+) \|(.*)$", PAGE, re.M)
    assert len(lines) == 12
    for job, level, rest in lines:
        area, stamina, coefficient, rank, manager, idol, items, following, source = cells(rest)
        row = tables.fan_event(job, int(level), int(area), LAST[job])
        assert [row.stamina, row.step, row.coefficient / 1000, row.rank_a, row.manager_exp, row.idol_exp, row.pieces,
                row.powder, row.next_exp] == sum(map(numbers, (stamina, coefficient, rank, manager, idol, items, following)), [])
        assert row.source == SOURCES[source]


def test_the_page_repeats_the_known_promotions():
    known = [(1, 3), (6, 5), (7, 6)]
    for level, area in known:
        line = next(line for line in PAGE.splitlines() if line.startswith(f"| 홍보 {level} |"))
        row = tables.promotion("act-pro-01", level, area, 65)
        assert [area, *row[:6]] == [numbers(cell)[0] for cell in cells(line)[1:8]] and row.source == tables.CAPTURED
    for name, job, last, area in (("홍보 65", "act-pro-01", 65, 124), ("촬영 60, 출연 60", "act-pro-02", 60, 125)):
        line = next(line for line in PAGE.splitlines() if line.startswith(f"| {name} |"))
        row = tables.promotion(job, last, area, last)
        assert [area, *row[:5]] == [numbers(cell)[0] for cell in cells(line)[1:7]] and row.source == tables.REPORTED
