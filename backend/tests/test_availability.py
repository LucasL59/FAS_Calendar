"""get_availability 空檔計算的測試"""

import asyncio
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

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

    def get_users(self, emails):
        return []


class _PartialCacheService:
    """只有前幾位使用者有行事曆快取"""

    def __init__(self, cached_count=1):
        self.cached_count = cached_count

    def get_all_calendars(self, emails):
        return {email: [] for email in emails[: self.cached_count]}

    def get_users(self, emails):
        return []


class _BusyCacheService:
    """a@example.com 在 15:00-16:45 有跨過「現在」(16:00) 的忙碌事件"""

    def get_all_calendars(self, emails):
        busy = SimpleNamespace(
            show_as="busy",
            start=SimpleNamespace(date_time=datetime(2026, 11, 30, 15, 0)),
            end=SimpleNamespace(date_time=datetime(2026, 11, 30, 16, 45)),
        )
        return {emails[0]: [busy], emails[1]: []}

    def get_users(self, emails):
        return []


class _CachedUserCacheService(_FakeCacheService):
    """a@example.com 在快取中有顯示名稱"""

    def get_users(self, emails):
        if "a@example.com" not in {email.lower() for email in emails}:
            return []
        return [
            SimpleNamespace(
                email="a@example.com",
                display_name="值班小明",
                color="#3174ad",
            )
        ]


class _FakeOnCallService:
    """預設沒有任何值班行程"""

    def get_all_events(self, users):
        return []


class _OnCallBusyService:
    """a@example.com 在 2026-12-01 全天值班"""

    def __init__(self):
        self.users_seen = []

    def get_all_events(self, users):
        self.users_seen = users
        oncall_user = next(
            (user for user in users if user.email.lower() == "a@example.com"),
            None,
        )
        display_name = oncall_user.display_name if oncall_user else "a"
        return [
            SimpleNamespace(
                show_as="busy",
                start=SimpleNamespace(date_time=datetime(2026, 12, 1, 0, 0, tzinfo=_TAIPEI_TZ)),
                end=SimpleNamespace(date_time=datetime(2026, 12, 2, 0, 0, tzinfo=_TAIPEI_TZ)),
                user_email="a@example.com",
                user_name=display_name,
            )
        ]


def _query(
    start: datetime,
    end: datetime,
    duration: int = 60,
    cache_service=None,
    oncall_service=None,
    users=None,
    work_start_hour=None,
    work_end_hour=None,
):
    work_hour_params = {}
    if work_start_hour is not None:
        work_hour_params["work_start_hour"] = work_start_hour
    if work_end_hour is not None:
        work_hour_params["work_end_hour"] = work_end_hour

    return asyncio.run(
        calendars_module.get_availability(
            start=start,
            end=end,
            duration=duration,
            users=users,
            settings=_FakeSettings(),
            cache_service=cache_service or _FakeCacheService(),
            oncall_service=oncall_service or _FakeOnCallService(),
            **work_hour_params,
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


def test_participant_without_cache_is_not_treated_available(monkeypatch):
    """部分參與者沒有快取時，不應只檢查其他人就回傳共同空檔"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        cache_service=_PartialCacheService(),
        users="a@example.com,b@example.com",
    )

    assert response.slots == []
    assert response.checked_users == ["a@example.com"]


def test_empty_cache_reports_no_checked_users():
    """完全沒有行事曆快取時，不代表已檢查任何參與者"""
    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        cache_service=_PartialCacheService(0),
        users="a@example.com,b@example.com",
    )

    assert response.slots == []
    assert response.checked_users == []


def test_oncall_day_blocks_common_availability(monkeypatch):
    """其中一位參與者全天值班時，該日不應回傳共同空檔"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)
    oncall_service = _OnCallBusyService()

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        cache_service=_CachedUserCacheService(),
        oncall_service=oncall_service,
    )

    assert response.slots == []
    assert [(user.email, user.display_name) for user in oncall_service.users_seen] == [
        ("a@example.com", "值班小明"),
        ("b@example.com", "b"),
    ]


def test_oncall_of_unselected_user_does_not_block_availability(monkeypatch):
    """未納入查詢成員的值班行程不應影響其他人的空檔"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)
    oncall_service = _OnCallBusyService()

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        cache_service=_CachedUserCacheService(),
        oncall_service=oncall_service,
        users="b@example.com",
    )

    assert response.slots
    assert response.slots[0].start == datetime(2026, 12, 1, 9, 0)
    assert response.slots[0].end == datetime(2026, 12, 1, 10, 0)
    assert [user.email for user in oncall_service.users_seen] == ["b@example.com"]


def test_custom_work_end_includes_evening_slots(monkeypatch):
    """工作時間延長到 20:00 時，18:00 後仍應回傳空檔"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        work_end_hour=20,
    )

    assert response.slots
    assert response.slots[-1].start == datetime(2026, 12, 1, 19, 0)
    assert response.slots[-1].end == datetime(2026, 12, 1, 20, 0)


def test_custom_work_start_includes_early_slots(monkeypatch):
    """工作開始時間提前到 08:00 時，09:00 前應回傳空檔"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        work_start_hour=8,
    )

    assert response.slots
    assert response.slots[0].start == datetime(2026, 12, 1, 8, 0)
    assert response.slots[0].end == datetime(2026, 12, 1, 9, 0)


def test_work_end_midnight_includes_final_slot(monkeypatch):
    """工作結束時間可設為 24:00，最後一個時段應跨到次日 00:00"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 12, 1, 0, 0),
        end=datetime(2026, 12, 1, 23, 59),
        work_start_hour=23,
        work_end_hour=24,
    )

    assert response.slots
    assert response.slots[-1].start == datetime(2026, 12, 1, 23, 0)
    assert response.slots[-1].end == datetime(2026, 12, 2, 0, 0)


def test_week_range_returns_slots_beyond_fifty(monkeypatch):
    """預設 7 天範圍的空檔超過 50 個時，後半週的時段不應被截掉"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    response = _query(
        start=datetime(2026, 11, 30, 0, 0),
        end=datetime(2026, 12, 6, 23, 59),
    )

    assert len(response.slots) > 50
    assert any(
        slot.start == datetime(2026, 12, 4, 9, 0) for slot in response.slots
    )


def test_query_start_must_be_before_end(monkeypatch):
    """查詢開始時間晚於或等於結束時間時回傳 400"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    with pytest.raises(HTTPException) as exc_info:
        _query(
            start=datetime(2026, 12, 1, 23, 59),
            end=datetime(2026, 12, 1, 0, 0),
        )

    assert exc_info.value.status_code == 400


def test_work_start_must_be_before_work_end(monkeypatch):
    """工作開始時間晚於或等於結束時間時回傳 400"""
    monkeypatch.setattr(calendars_module, "datetime", _FixedDateTime)

    with pytest.raises(HTTPException) as exc_info:
        _query(
            start=datetime(2026, 12, 1, 0, 0),
            end=datetime(2026, 12, 1, 23, 59),
            work_start_hour=18,
            work_end_hour=18,
        )

    assert exc_info.value.status_code == 400
