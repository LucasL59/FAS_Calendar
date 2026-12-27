import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import app.services.sync_service as sync_service_module
from app.config import Settings
from app.services.cache_service import CacheService
from app.services.graph_service import GraphService
from app.services.sync_service import SyncService


class StubGraphService:
    def __init__(self):
        self.calendar_calls = []

    async def get_users_info(self, user_emails):
        return [
            SimpleNamespace(email=email, display_name=email.split("@")[0])
            for email in user_emails
        ]

    async def get_team_calendars(self, user_emails, start_date, end_date, display_names):
        self.calendar_calls.append((start_date, end_date))
        return {email: [] for email in user_emails}, {}


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc)
        if tz is None:
            return fixed.astimezone().replace(tzinfo=None)
        return fixed.astimezone(tz)


def test_sync_date_range_uses_configured_timezone(monkeypatch):
    settings = Settings(user_emails="alice@example.com", timezone="Asia/Taipei")
    graph_service = StubGraphService()
    service = SyncService(graph_service, CacheService(settings), settings)
    monkeypatch.setattr(sync_service_module, "datetime", FixedDateTime)

    assert asyncio.run(service.sync_calendars()) is True

    start_date, end_date = graph_service.calendar_calls[0]
    taipei = ZoneInfo("Asia/Taipei")
    expected_today = datetime(2026, 12, 27, tzinfo=taipei)

    assert start_date == expected_today - timedelta(days=settings.sync_days_back)
    assert end_date == expected_today + timedelta(days=settings.sync_days_ahead)
    assert start_date.utcoffset() == timedelta(hours=8)


def test_graph_calendar_query_converts_aware_dates_to_utc(monkeypatch):
    settings = Settings(timezone="Asia/Taipei", sync_days_ahead=60)
    service = GraphService(settings)
    requested_urls = []

    async def fake_make_request(method, url, **kwargs):
        requested_urls.append(url)
        return {"value": []}

    monkeypatch.setattr(service, "_make_request", fake_make_request)
    start_date = datetime(2026, 12, 27, tzinfo=ZoneInfo("Asia/Taipei"))
    end_date = start_date + timedelta(days=settings.sync_days_ahead)

    events = asyncio.run(
        service.get_user_calendar("alice@example.com", start_date, end_date, "Alice")
    )

    assert events == []
    assert len(requested_urls) == 1
    query = parse_qs(urlsplit(requested_urls[0]).query)
    assert query["startDateTime"] == ["2026-12-26T16:00:00Z"]
    assert query["endDateTime"] == ["2027-02-24T16:00:00Z"]
