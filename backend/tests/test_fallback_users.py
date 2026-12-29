"""空快取時，三個端點的預設使用者必須是信箱前綴與 #3174ad。"""

import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import Settings  # noqa: E402
from app.models.calendar import CalendarEvent, DateTimeInfo, UserInfo  # noqa: E402
from app.routers.calendars import (  # noqa: E402
    _fallback_users,
    _resolve_user_emails,
    get_cache_service,
    get_oncall_service,
    get_settings,
    router,
)

_EMAILS = ["alice@example.com", "bob@example.com"]
_EXPECTED = [
    ("alice@example.com", "alice", "#3174ad"),
    ("bob@example.com", "bob", "#3174ad"),
]
_QUERY_EMAILS = ["carol@example.com", "dave@example.com"]
_QUERY_EXPECTED = [
    ("carol@example.com", "carol", "#3174ad"),
    ("dave@example.com", "dave", "#3174ad"),
]


def _rows(users):
    return [
        (
            user["email"],
            user.get("displayName", user.get("display_name")),
            user["color"],
        )
        for user in users
    ]


def _client(cached_users=None, oncall_events=None, calendars=None, last_sync=None):
    app = FastAPI()
    app.include_router(router)

    settings = MagicMock()
    settings.user_email_list = list(_EMAILS)
    settings.timezone_info = ZoneInfo("Asia/Taipei")

    cache = MagicMock()
    cache.last_sync = last_sync
    cache.get_users.return_value = cached_users or []
    cache.get_all_calendars.return_value = calendars if calendars is not None else {}

    oncall = MagicMock()
    oncall.get_all_events.return_value = oncall_events or []

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_cache_service] = lambda: cache
    app.dependency_overrides[get_oncall_service] = lambda: oncall
    return TestClient(app), oncall


def test_fallback_users_name_and_color():
    users = _fallback_users(_EMAILS)
    assert [(user.email, user.display_name, user.color) for user in users] == _EXPECTED


def test_resolve_user_emails_matches_query_or_settings():
    settings = Settings(user_emails="alice@example.com,bob@example.com")
    users = " carol@example.com, ,dave@example.com "

    assert _resolve_user_emails(users, settings) == _QUERY_EMAILS
    assert _resolve_user_emails(None, settings) == _EMAILS
    assert _resolve_user_emails("", settings) == _EMAILS
    assert _resolve_user_emails(" ", settings) == []
    assert _resolve_user_emails(",,,", settings) == []


def test_get_users_empty_cache_returns_fallback():
    client, _oncall = _client()
    with client:
        response = client.get("/api/users")
    assert response.status_code == 200
    assert _rows(response.json()) == _EXPECTED


def test_get_events_empty_cache_returns_fallback_users():
    client, _oncall = _client()
    with client:
        response = client.get("/api/calendars/events")
    assert response.status_code == 200
    body = response.json()
    assert _rows(body["users"]) == _EXPECTED
    assert body["calendars"] == {email: [] for email in _EMAILS}


def test_get_events_empty_calendars_keeps_cached_users_and_oncall():
    cached_users = [
        UserInfo(email="alice@example.com", display_name="Alice Chen", color="#e81123"),
        UserInfo(email="bob@example.com", display_name="Bob Lin", color="#107c10"),
    ]
    oncall_event = CalendarEvent(
        id="oncall-1",
        subject="值班｜Alice Chen",
        start=DateTimeInfo(date_time=datetime(2026, 12, 1)),
        end=DateTimeInfo(date_time=datetime(2026, 12, 8)),
        is_all_day=True,
        user_email="alice@example.com",
        user_name="Alice Chen",
    )
    client, oncall = _client(cached_users=cached_users, oncall_events=[oncall_event])

    with client:
        response = client.get("/api/calendars/events")

    assert response.status_code == 200
    body = response.json()
    assert _rows(body["users"]) == [
        ("alice@example.com", "Alice Chen", "#e81123"),
        ("bob@example.com", "Bob Lin", "#107c10"),
    ]
    assert body["calendars"] == {email: [] for email in _EMAILS}
    assert [event["id"] for event in body["oncallEvents"]] == ["oncall-1"]
    assert body["oncallEvents"][0]["userName"] == "Alice Chen"
    assert oncall.get_all_events.call_args[0][0] == cached_users


def test_get_events_cached_events_filters_calendars_and_oncall():
    cached_users = [
        UserInfo(email="alice@example.com", display_name="Alice Chen", color="#e81123"),
        UserInfo(email="bob@example.com", display_name="Bob Lin", color="#107c10"),
    ]

    def event(event_id, start, end):
        return CalendarEvent(
            id=event_id,
            subject=event_id,
            start=DateTimeInfo(date_time=start),
            end=DateTimeInfo(date_time=end),
            is_all_day=False,
            user_email="alice@example.com",
            user_name="Alice Chen",
        )

    calendar_in = event(
        "calendar-in", datetime(2026, 12, 2, 10), datetime(2026, 12, 2, 11)
    )
    calendar_before = event(
        "calendar-before", datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 11)
    )
    calendar_after = event(
        "calendar-after", datetime(2026, 12, 4, 10), datetime(2026, 12, 4, 11)
    )
    oncall_in = event(
        "oncall-in", datetime(2026, 12, 2, 9), datetime(2026, 12, 2, 18)
    )
    oncall_out = event(
        "oncall-out", datetime(2026, 12, 4, 9), datetime(2026, 12, 4, 18)
    )
    last_sync = datetime(2026, 12, 1, 12)
    client, oncall = _client(
        cached_users=cached_users,
        oncall_events=[oncall_in, oncall_out],
        calendars={
            "alice@example.com": [calendar_in, calendar_before, calendar_after],
            "bob@example.com": [],
        },
        last_sync=last_sync,
    )

    with client:
        response = client.get(
            "/api/calendars/events",
            params={"start": "2026-12-02T00:00:00", "end": "2026-12-03T00:00:00"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["lastSync"] == "2026-12-01T12:00:00"
    assert _rows(body["users"]) == [
        ("alice@example.com", "Alice Chen", "#e81123"),
        ("bob@example.com", "Bob Lin", "#107c10"),
    ]
    assert [event["id"] for event in body["calendars"]["alice@example.com"]] == [
        "calendar-in"
    ]
    assert body["calendars"]["bob@example.com"] == []
    assert [event["id"] for event in body["oncallEvents"]] == ["oncall-in"]
    assert oncall.get_all_events.call_args[0][0] == cached_users


def test_get_oncall_empty_cache_passes_fallback_users():
    client, oncall = _client()
    seen = {}

    def capture(user_infos):
        seen["users"] = [
            {"email": user.email, "displayName": user.display_name, "color": user.color}
            for user in user_infos
        ]
        return []

    oncall.get_all_events.side_effect = capture
    with client:
        response = client.get("/api/calendars/oncall")
    assert response.status_code == 200
    assert response.json() == []
    assert _rows(seen["users"]) == _EXPECTED


def test_users_query_parsing_matches_events_and_availability():
    client, _oncall = _client(
        cached_users=[
            UserInfo(email="carol@example.com", display_name="carol", color="#3174ad"),
            UserInfo(email="dave@example.com", display_name="dave", color="#3174ad"),
        ],
        calendars={email: [] for email in _QUERY_EMAILS},
    )
    users = " carol@example.com, ,dave@example.com "
    availability_params = {
        "start": "2026-11-30T00:00:00",
        "end": "2026-11-30T23:59:59",
        "users": users,
    }

    with client:
        events_response = client.get("/api/calendars/events", params={"users": users})
        availability_response = client.get(
            "/api/calendars/availability", params=availability_params
        )

    assert events_response.status_code == 200
    assert availability_response.status_code == 200
    assert _rows(events_response.json()["users"]) == _QUERY_EXPECTED
    assert availability_response.json()["checkedUsers"] == _QUERY_EMAILS


def test_availability_without_users_uses_settings_list():
    client, _oncall = _client(calendars={email: [] for email in _EMAILS})
    params = {"start": "2026-11-30T00:00:00", "end": "2026-11-30T23:59:59"}

    with client:
        response = client.get("/api/calendars/availability", params=params)

    assert response.status_code == 200
    assert response.json()["checkedUsers"] == _EMAILS


def test_events_empty_users_query_uses_settings_list():
    client, _oncall = _client()

    with client:
        response = client.get("/api/calendars/events", params={"users": ""})

    assert response.status_code == 200
    assert _rows(response.json()["users"]) == _EXPECTED


@pytest.mark.parametrize("users", [" ", ",,,"])
def test_events_blank_users_query_returns_empty(users):
    client, _oncall = _client()

    with client:
        response = client.get("/api/calendars/events", params={"users": users})

    assert response.status_code == 200
    assert response.json()["users"] == []
    assert response.json()["calendars"] == {}


def test_availability_empty_users_query_uses_settings_list():
    client, _oncall = _client(calendars={email: [] for email in _EMAILS})
    params = {
        "start": "2026-11-30T00:00:00",
        "end": "2026-11-30T23:59:59",
        "users": "",
    }

    with client:
        response = client.get("/api/calendars/availability", params=params)

    assert response.status_code == 200
    assert response.json()["checkedUsers"] == _EMAILS


@pytest.mark.parametrize("users", [" ", ",,,"])
def test_availability_blank_users_query_returns_empty(users):
    client, _oncall = _client()
    params = {
        "start": "2026-11-30T00:00:00",
        "end": "2026-11-30T23:59:59",
        "users": users,
    }

    with client:
        response = client.get("/api/calendars/availability", params=params)

    assert response.status_code == 200
    assert response.json()["slots"] == []
    assert response.json()["checkedUsers"] == []


def test_settings_csv_parsing_rules():
    assert Settings(user_emails="").user_email_list == []
    assert Settings(allowed_origins="").allowed_origin_list == ["*"]

    settings = Settings(
        user_emails=" alice@example.com, ,bob@example.com ",
        allowed_origins=" http://a.test, ,http://b.test ",
    )
    assert settings.user_email_list == _EMAILS
    assert settings.allowed_origin_list == ["http://a.test", "http://b.test"]
