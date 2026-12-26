"""get_events 日期範圍與時區處理的測試"""

import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.calendar import CalendarEvent, DateTimeInfo  # noqa: E402
from app.routers import calendars as calendars_module  # noqa: E402

_TAIPEI_TZ = timezone(timedelta(hours=8))


class _FakeSettings:
    timezone_info = _TAIPEI_TZ
    user_email_list = ["a@example.com"]


class _FakeCacheService:
    def __init__(self, events):
        self.events = events
        self.last_sync = None

    def get_all_calendars(self, emails):
        return {emails[0]: self.events}

    def get_users(self, emails):
        return []


class _FakeOnCallService:
    def __init__(self, events=()):
        self.events = list(events)

    def get_all_events(self, users):
        return self.events


def _event(event_id, start, end):
    return CalendarEvent(
        id=event_id,
        subject=event_id,
        start=DateTimeInfo(date_time=start),
        end=DateTimeInfo(date_time=end),
        is_all_day=False,
        user_email="a@example.com",
        user_name="Alice",
    )


def _query(start, end, events, oncall_events=()):
    return asyncio.run(
        calendars_module.get_events(
            start=start,
            end=end,
            users=None,
            settings=_FakeSettings(),
            cache_service=_FakeCacheService(events),
            oncall_service=_FakeOnCallService(oncall_events),
        )
    )


def _ids(events):
    return [event["id"] if isinstance(event, dict) else event.id for event in events]


def test_naive_range_filters_aware_events_in_configured_timezone():
    """無時區查詢視為設定時區，與帶時區事件比較時不丟 TypeError"""
    inside = _event(
        "calendar-in",
        datetime(2026, 12, 1, 7, 0, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 1, 7, 45, tzinfo=_TAIPEI_TZ),
    )
    before = _event(
        "calendar-before",
        datetime(2026, 11, 30, 7, 30, tzinfo=_TAIPEI_TZ),
        datetime(2026, 11, 30, 8, 30, tzinfo=_TAIPEI_TZ),
    )
    after = _event(
        "calendar-after",
        datetime(2026, 12, 2, 7, 30, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 2, 8, 30, tzinfo=_TAIPEI_TZ),
    )
    oncall_in = _event(
        "oncall-in",
        datetime(2026, 12, 1, 9, 0, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 1, 18, 0, tzinfo=_TAIPEI_TZ),
    )
    oncall_out = _event(
        "oncall-out",
        datetime(2026, 12, 3, 9, 0, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 3, 18, 0, tzinfo=_TAIPEI_TZ),
    )

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 2, 0, 0),
        events=[inside, before, after],
        oncall_events=[oncall_in, oncall_out],
    )

    body = response.model_dump(by_alias=True)
    assert _ids(body["calendars"]["a@example.com"]) == ["calendar-in"]
    assert _ids(body["oncallEvents"]) == ["oncall-in"]


def test_aware_range_is_converted_to_configured_timezone_before_filtering():
    """帶 UTC 時區的查詢仍依設定時區的同一時間範圍篩選"""
    inside = _event(
        "inside",
        datetime(2026, 12, 1, 23, 30, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 1, 23, 45, tzinfo=_TAIPEI_TZ),
    )
    before = _event(
        "before",
        datetime(2026, 12, 1, 22, 0, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 1, 22, 30, tzinfo=_TAIPEI_TZ),
    )
    after = _event(
        "after",
        datetime(2026, 12, 2, 0, 30, tzinfo=_TAIPEI_TZ),
        datetime(2026, 12, 2, 1, 0, tzinfo=_TAIPEI_TZ),
    )

    response = _query(
        start=datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc),
        events=[inside, before, after],
    )

    assert _ids(response.calendars["a@example.com"]) == ["inside"]
