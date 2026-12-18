"""GraphService 使用設定時區的回歸測試"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.services.graph_service import GraphService


def _settings_stub() -> SimpleNamespace:
    return SimpleNamespace(
        timezone="Asia/Tokyo",
        timezone_info=ZoneInfo("Asia/Tokyo"),
        is_azure_configured=False,
    )


class _FakeResponse:
    content = b"{}"

    def raise_for_status(self) -> None:
        pass

    def json(self) -> dict:
        return {}


class _FakeClient:
    def __init__(self) -> None:
        self.requests = []

    async def request(self, method: str, url: str, **kwargs) -> _FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        return _FakeResponse()


def _install_fake_transport(service: GraphService) -> _FakeClient:
    client = _FakeClient()

    async def fake_token() -> str:
        return "fake-token"

    async def fake_client() -> _FakeClient:
        return client

    service._get_access_token = fake_token
    service._get_http_client = fake_client
    return client


def test_make_request_sends_configured_timezone_prefer_header():
    service = GraphService(settings=_settings_stub())
    client = _install_fake_transport(service)

    asyncio.run(service._make_request("GET", "https://graph.example.test/users"))

    headers = client.requests[0]["headers"]
    assert headers["Prefer"] == 'outlook.timezone="Asia/Tokyo"'


def test_missing_event_timezone_defaults_to_configured_timezone():
    service = GraphService(settings=_settings_stub())

    async def fake_request(method: str, url: str, **kwargs) -> dict:
        return {
            "value": [
                {
                    "id": "evt-tokyo",
                    "subject": "東京會議",
                    "start": {"dateTime": "2026-01-05T09:00:00"},
                    "end": {"dateTime": "2026-01-05T10:00:00"},
                }
            ]
        }

    service._make_request = fake_request

    events = asyncio.run(
        service.get_user_calendar(
            "user@example.com",
            datetime(2026, 1, 1),
            datetime(2026, 12, 31),
            display_name="測試使用者",
        )
    )

    assert len(events) == 1
    assert events[0].start.time_zone == "Asia/Tokyo"
    assert events[0].end.time_zone == "Asia/Tokyo"
    assert events[0].start.date_time.utcoffset().total_seconds() == 9 * 60 * 60
