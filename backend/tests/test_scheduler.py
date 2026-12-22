"""Cron expressions: weekday numbers as in a normal crontab."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from finanzen.scheduler import cron_trigger, cron_weekdays

BERLIN = ZoneInfo("Europe/Berlin")


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("*", "*"),
        ("1-5", "mon,tue,wed,thu,fri"),
        ("0", "sun"),
        ("7", "sun"),
        ("5-7", "sun,fri,sat"),
        ("1,3", "mon,wed"),
        ("*/2", "sun,tue,thu,sat"),
        ("1-5/2", "mon,wed,fri"),
        ("MON-FRI", "mon,tue,wed,thu,fri"),
        ("fri-mon", "sun,mon,fri,sat"),
        ("sat-sun", "sun,sat"),
    ],
)
def test_weekday_field(field, expected):
    assert cron_weekdays(field) == expected


def test_workdays_run_monday_to_friday():
    trigger = cron_trigger("30 23 * * 1-5")
    now, days = datetime(2026, 12, 18, 12, tzinfo=BERLIN), []  # a Friday
    for _ in range(3):
        fire = trigger.get_next_fire_time(None, now)
        days.append((fire.strftime("%a %d"), fire.hour, fire.minute))
        now = fire + timedelta(minutes=1)
    assert days == [("Fri 18", 23, 30), ("Mon 21", 23, 30), ("Tue 22", 23, 30)]


@pytest.mark.parametrize("expression", ["", "30 23 * *", "30 23 * * 8", "30 23 * * foo", "30 23 * * 1/0", "99 23 * * *"])
def test_invalid_expressions(expression):
    with pytest.raises(ValueError):
        cron_trigger(expression)
