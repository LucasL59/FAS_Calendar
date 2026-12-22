"""get_availability 工作日光標對齊的迴歸測試"""

import asyncio
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.routers import calendars as calendars_module  # noqa: E402

_TAIPEI_TZ = timezone(timedelta(hours=8))
_FRIDAY_EVENING = datetime(2026, 12, 4, 18, 30)
_SATURDAY_MORNING = datetime(2026, 12, 5, 10, 15)


def _fixed_datetime_class(fixed_now):
    """建立固定 datetime.now() 回傳值的 datetime 類別"""

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            if tz is None:
                return fixed_now
            return fixed_now.replace(tzinfo=_TAIPEI_TZ).astimezone(tz)

    return FixedDateTime


class _FakeSettings:
    timezone_info = _TAIPEI_TZ
    user_email_list = ["a@example.com", "b@example.com"]


class _EmptyCacheService:
    def get_all_calendars(self, emails):
        return {email: [] for email in emails}

    def get_users(self, emails):
        return []


class _MondayBusyCacheService(_EmptyCacheService):
    """週一 16:30-17:30 的忙碌事件會使下一個一小時空檔超過 18:00"""

    def get_all_calendars(self, emails):
        busy = SimpleNamespace(
            show_as="busy",
            start=SimpleNamespace(date_time=datetime(2026, 12, 7, 16, 30)),
            end=SimpleNamespace(date_time=datetime(2026, 12, 7, 17, 30)),
        )
        return {emails[0]: [busy], emails[1]: []}


class _FakeOnCallService:
    def get_all_events(self, users):
        return []


def _query(
    start: datetime,
    end: datetime,
    cache_service=None,
    work_start_hour: int = 9,
    work_end_hour: int = 18,
):
    return asyncio.run(
        calendars_module.get_availability(
            start=start,
            end=end,
            duration=60,
            users=None,
            work_start_hour=work_start_hour,
            work_end_hour=work_end_hour,
            settings=_FakeSettings(),
            cache_service=cache_service or _EmptyCacheService(),
            oncall_service=_FakeOnCallService(),
        )
    )


def test_after_hours_weekend_and_day_end_keep_shared_alignment(monkeypatch):
    """週五下班後查詢會跳過週末，被忙碌擠出下班時間後也跳到下一工作日"""
    monkeypatch.setattr(
        calendars_module, "datetime", _fixed_datetime_class(_FRIDAY_EVENING)
    )

    response = _query(
        start=datetime(2026, 12, 4, 0, 0),
        end=datetime(2026, 12, 8, 23, 59),
        cache_service=_MondayBusyCacheService(),
    )

    assert response.slots
    assert all(slot.start.weekday() < 5 for slot in response.slots)
    assert all(slot.start.hour < 18 for slot in response.slots)
    assert response.slots[0].start == datetime(2026, 12, 7, 9, 0)

    monday_slots = [
        slot for slot in response.slots if slot.start.date() == date(2026, 12, 7)
    ]
    tuesday_slots = [
        slot for slot in response.slots if slot.start.date() == date(2026, 12, 8)
    ]
    assert monday_slots[-1].start == datetime(2026, 12, 7, 15, 30)
    assert monday_slots[-1].end == datetime(2026, 12, 7, 16, 30)
    assert tuesday_slots[0].start == datetime(2026, 12, 8, 9, 0)


def test_saturday_morning_starts_at_next_workday(monkeypatch):
    """週六上午查詢時，第一個空檔仍是下週一工作開始時間"""
    monkeypatch.setattr(
        calendars_module, "datetime", _fixed_datetime_class(_SATURDAY_MORNING)
    )

    response = _query(
        start=datetime(2026, 12, 5, 0, 0),
        end=datetime(2026, 12, 7, 23, 59),
    )

    assert response.slots
    assert response.slots[0].start == datetime(2026, 12, 7, 9, 0)
    assert all(slot.start.weekday() < 5 for slot in response.slots)


def test_work_end_24_still_means_next_midnight(monkeypatch):
    """work_end_hour=24 的當日結束時刻仍是隔日 00:00"""
    monkeypatch.setattr(
        calendars_module, "datetime", _fixed_datetime_class(_SATURDAY_MORNING)
    )

    response = _query(
        start=datetime(2026, 12, 7, 0, 0),
        end=datetime(2026, 12, 7, 23, 59),
        work_start_hour=23,
        work_end_hour=24,
    )

    assert [(slot.start, slot.end) for slot in response.slots] == [
        (datetime(2026, 12, 7, 23, 0), datetime(2026, 12, 8, 0, 0))
    ]
