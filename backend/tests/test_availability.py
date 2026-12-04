"""get_availability 不回傳已過去時段的測試"""

import asyncio
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.routers import calendars as calendars_module  # noqa: E402

# 固定「現在」為 2026-11-30 (週一) 16:00 Asia/Taipei
_TAIPEI_TZ = timezone(timedelta(hours=8))
_NOW = datetime(2026, 11, 30, 16, 0)


class _FixedDateTime(datetime):
    """固定 datetime.now() 回傳值，讓測試不受實際執行時間影響"""

    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return _NOW
        return _NOW.replace(tzinfo=_TAIPEI_TZ).astimezone(tz)


_NOW_LATE = datetime(2026, 11, 30, 16, 15)


class _FixedDateTimeLate(_FixedDateTime):
    """固定「現在」為 16:15，驗證非整點查詢會進位到下一個 30 分鐘刻度"""

    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return _NOW_LATE
        return _NOW_LATE.replace(tzinfo=_TAIPEI_TZ).astimezone(tz)


class _FakeSettings:
    timezone_info = _TAIPEI_TZ
    user_email_list = ["a@example.com", "b@example.com"]


class _FakeCacheService:
    """所有使用者行事曆皆為空，所有時段理論上都可用"""

    def get_all_calendars(self, emails):
        return {email: [] for email in emails}


class _BusyCacheService:
    """a@example.com 在 15:00-16:45 有跨過「現在」(16:00) 的忙碌事件"""

    def get_all_calendars(self, emails):
        busy = SimpleNamespace(
            show_as="busy",
            start=SimpleNamespace(date_time=datetime(2026, 11, 30, 15, 0)),
            end=SimpleNamespace(date_time=datetime(2026, 11, 30, 16, 45)),
        )
        return {emails[0]: [busy], emails[1]: []}


def _query(start: datetime, end: datetime, duration: int = 60, cache_service=None):
    return asyncio.run(
        calendars_module.get_availability(
            start=start,
            end=end,
            duration=duration,
            users=None,
            settings=_FakeSettings(),
            cache_service=cache_service or _FakeCacheService(),
        )
    )


def test_today_past_slots_are_not_returned(monkeypatch):
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 11, 30, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
    )

    assert response.slots
    assert all(slot.start >= _NOW for slot in response.slots)

    today_slots = [
        slot for slot in response.slots if slot.start.date() == date(2026, 11, 30)
    ]
    # 16:00 查詢時，今天最早只能從下一個 30 分鐘刻度 16:30 開始
    assert today_slots[0].start == datetime(2026, 11, 30, 16, 30)


def test_fully_past_range_returns_no_slots(monkeypatch):
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 11, 27, 0, 0),
        end=datetime(2026, 11, 27, 23, 59),
    )

    assert response.slots == []


def test_future_range_is_unchanged(monkeypatch):
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
    )

    assert response.slots[0].start == datetime(2026, 12, 1, 9, 0)
    assert response.slots[0].end == datetime(2026, 12, 1, 10, 0)


def test_non_hour_now_rounds_up_to_next_slot(monkeypatch):
    """非整點的「現在」(16:15) 應從下一個 30 分鐘刻度 16:30 開始"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTimeLate)

    response = _query(
        start=datetime(2026, 11, 30, 0, 0),
        end=datetime(2026, 11, 30, 23, 59),
    )

    today_slots = [
        slot for slot in response.slots if slot.start.date() == date(2026, 11, 30)
    ]
    assert today_slots[0].start == datetime(2026, 11, 30, 16, 30)


def test_timezone_aware_range_uses_taipei(monkeypatch):
    """帶 UTC 時區的起迄參數應先轉成設定時區 (Asia/Taipei) 再比較"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 11, 29, 16, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 1, 15, 59, tzinfo=timezone.utc),
    )

    assert response.slots
    assert all(slot.start >= _NOW for slot in response.slots)
    today_slots = [
        slot for slot in response.slots if slot.start.date() == date(2026, 11, 30)
    ]
    assert today_slots[0].start == datetime(2026, 11, 30, 16, 30)


def test_busy_slot_covering_now_is_skipped(monkeypatch):
    """跨過「現在」的忙碌時段不會回傳，空檔從忙碌結束後開始"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 11, 30, 0, 0),
        end=datetime(2026, 11, 30, 23, 59),
        cache_service=_BusyCacheService(),
    )

    today_slots = [
        slot for slot in response.slots if slot.start.date() == date(2026, 11, 30)
    ]
    assert today_slots[0].start == datetime(2026, 11, 30, 16, 45)
    assert today_slots[0].end == datetime(2026, 11, 30, 17, 45)
