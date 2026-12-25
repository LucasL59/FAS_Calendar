"""同步時沿用已查到的顯示名稱，不對每位使用者多查一次 /users"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.services.cache_service import CacheService
from app.services.graph_service import GraphService
from app.services.sync_service import SyncService

A, B = "amy@example.com", "ben@example.com"


def _settings_stub() -> SimpleNamespace:
    return SimpleNamespace(
        timezone="Asia/Taipei",
        timezone_info=ZoneInfo("Asia/Taipei"),
        is_azure_configured=False,
        user_email_list=[A, B],
        sync_days_back=365,
        sync_days_ahead=60,
        sync_interval_minutes=10,
        cache_duration_minutes=15,
    )


def _event(event_id: str) -> dict:
    when = {"dateTime": "2026-12-01T10:00:00", "timeZone": "Asia/Taipei"}
    return {"id": event_id, "subject": event_id, "start": when, "end": when, "showAs": "busy"}


def _is_user_request(url: str) -> bool:
    """GET /users/{email} 查使用者資訊的請求（calendarView 不算）"""
    return "calendarView" not in url


class Env:
    """假 Graph：記錄每次 _make_request 的 URL，可讓使用者查詢失敗。"""

    def __init__(self, fail_users: bool = False):
        settings = _settings_stub()
        self.urls = []
        graph = GraphService(settings)

        async def fake_request(method, url, **kwargs):
            self.urls.append(url)
            if _is_user_request(url):
                if fail_users:
                    raise ValueError("boom")
                return {"displayName": "艾米" if "amy" in url else "小斌"}
            owner = "amy" if "amy" in url else "ben"
            return {"value": [_event(f"evt-{owner}")]}

        graph._make_request = fake_request
        self.graph = graph
        self.cache = CacheService(settings)
        self.service = SyncService(graph, self.cache, settings)

    def sync(self) -> bool:
        return asyncio.run(self.service.sync_calendars())

    def user_requests(self) -> list:
        return [url for url in self.urls if _is_user_request(url)]


def test_sync_lookups_each_user_once_and_reuses_display_name():
    env = Env()
    assert env.sync() is True

    # 每位使用者只查一次 /users；抓行事曆時沿用同一份顯示名稱
    assert len(env.user_requests()) == 2
    assert [e.user_name for e in env.cache.get_calendar(A)] == ["艾米"]
    assert [e.user_name for e in env.cache.get_calendar(B)] == ["小斌"]


def test_team_calendars_with_display_names_skips_user_lookup():
    env = Env()
    calendars, errors = asyncio.run(
        env.graph.get_team_calendars(
            [A, B],
            datetime(2026, 1, 1),
            datetime(2026, 12, 31),
            {A: "艾米", B: "小斌"},
        )
    )

    assert errors == {}
    assert env.user_requests() == []
    assert [e.user_name for e in calendars[A]] == ["艾米"]
    assert [e.user_name for e in calendars[B]] == ["小斌"]


def test_team_calendars_without_display_names_keeps_user_lookup():
    env = Env()
    calendars, errors = asyncio.run(
        env.graph.get_team_calendars(
            [A], datetime(2026, 1, 1), datetime(2026, 12, 31)
        )
    )

    assert errors == {}
    assert len(env.user_requests()) == 1
    assert [e.user_name for e in calendars[A]] == ["艾米"]


def test_user_lookup_failure_falls_back_to_email_prefix():
    env = Env(fail_users=True)
    assert env.sync() is True

    # 快取使用者與事件上的名稱都退回信箱前綴
    assert env.cache.get_user(A).display_name == "amy"
    assert [e.user_name for e in env.cache.get_calendar(A)] == ["amy"]
    assert [e.user_name for e in env.cache.get_calendar(B)] == ["ben"]


def test_get_users_info_gather_failure_falls_back_to_email_prefix():
    env = Env()

    async def fail_lookup(email):
        raise ValueError("boom")

    env.graph.get_user_info = fail_lookup
    users = asyncio.run(env.graph.get_users_info([A]))

    assert users[0].email == A
    assert users[0].display_name == "amy"
    assert users[0].color == GraphService.USER_COLORS[0]
