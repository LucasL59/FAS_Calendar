"""同步失敗要如實回報，並保留上次成功的行事曆"""

import asyncio
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from app.routers.calendars import trigger_sync
from app.services.cache_service import CacheService
from app.services.graph_service import GraphService
from app.services.sync_service import SyncService

A, B = "amy@example.com", "ben@example.com"
EXPIRED = "Microsoft Entra ID error '(invalid_client) AADSTS7000222: keys for app 'secret-app-id' are expired"


def _event(event_id: str) -> dict:
    when = {"dateTime": "2026-12-01T10:00:00", "timeZone": "Asia/Taipei"}
    return {"id": event_id, "subject": event_id, "start": when, "end": when, "showAs": "busy"}


class Env:
    def __init__(self):
        settings = SimpleNamespace(
            timezone="Asia/Taipei", timezone_info=ZoneInfo("Asia/Taipei"), is_azure_configured=True,
            user_email_list=[A, B], sync_days_back=365, sync_days_ahead=60,
            sync_interval_minutes=10, cache_duration_minutes=15,
        )
        self.down = {}                      # email -> 例外
        graph = GraphService(settings)

        async def fake_request(method, url, **kwargs):
            email = A if "amy" in url else B
            if email in self.down:
                raise self.down[email]
            return {"displayName": "x", "value": [_event(email)]}

        graph._make_request = fake_request
        self.cache = CacheService(settings)
        self.service = SyncService(graph, self.cache, settings)

    def sync(self):
        return asyncio.run(self.service.sync_calendars())


def test_all_users_failing_is_reported_as_failure():
    env = Env()
    env.down = {A: ValueError(EXPIRED), B: ValueError(EXPIRED)}
    assert env.sync() is False
    assert "密碼已過期" in env.cache.error_message
    assert "secret-app-id" not in env.cache.error_message
    assert env.cache.last_sync is None


def test_total_failure_keeps_previous_events_and_sync_time():
    env = Env()
    assert env.sync() is True
    before = env.cache.last_sync
    env.down = {A: ValueError("boom"), B: ValueError("boom")}
    assert env.sync() is False
    assert [e.id for e in env.cache.get_calendar(A)] == [A]
    assert env.cache.last_sync == before


def test_failed_user_lookup_keeps_cached_display_name():
    env = Env()
    assert env.sync() is True
    before = env.cache.last_sync
    env.down = {A: ValueError("boom"), B: ValueError("boom")}
    assert env.sync() is False
    assert env.cache.get_user(A).display_name == "x"
    assert env.cache.get_user(B).display_name == "x"
    assert env.cache.last_sync == before


def test_partial_failure_keeps_that_user_and_names_them():
    env = Env()
    env.sync()
    env.down = {B: ValueError("boom")}
    assert env.sync() is True
    assert "ben" in env.cache.error_message and "amy" not in env.cache.error_message
    assert [e.id for e in env.cache.get_calendar(B)] == [B]


def test_kept_events_survive_cache_expiry():
    env = Env()
    env.sync()
    env.cache._calendar_cache.clear()       # 等同 TTL 到期
    env.down = {B: ValueError("boom")}
    env.sync()
    assert [e.id for e in env.cache.get_calendar(B)] == [B]


def test_recovery_clears_the_error():
    env = Env()
    env.down = {B: ValueError("boom")}
    env.sync()
    assert env.cache.error_message
    env.down = {}
    assert env.sync() is True
    assert env.cache.error_message is None


def test_manual_sync_response_tells_partial_and_total_failure(monkeypatch):
    env = Env()
    monkeypatch.setattr("app.routers.calendars._cache_service", env.cache)
    assert asyncio.run(trigger_sync(env.service))["success"] is True
    env.down = {B: ValueError("boom")}
    partial = asyncio.run(trigger_sync(env.service))
    assert partial["success"] is False and "ben" in partial["message"]
    env.down = {A: ValueError("boom"), B: ValueError("boom")}
    with pytest.raises(HTTPException) as caught:
        asyncio.run(trigger_sync(env.service))
    assert caught.value.status_code == 500
