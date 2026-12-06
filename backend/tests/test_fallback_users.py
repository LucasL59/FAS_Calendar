"""空快取時，三個端點的預設使用者必須是信箱前綴與 #3174ad。"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.routers.calendars import (  # noqa: E402
    _fallback_users,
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


def _rows(users):
    return [
        (
            user["email"],
            user.get("displayName", user.get("display_name")),
            user["color"],
        )
        for user in users
    ]


def _client():
    app = FastAPI()
    app.include_router(router)

    settings = MagicMock()
    settings.user_email_list = list(_EMAILS)

    cache = MagicMock()
    cache.last_sync = None
    cache.get_users.return_value = []
    cache.get_all_calendars.return_value = {}

    oncall = MagicMock()
    oncall.get_all_events.return_value = []

    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_cache_service] = lambda: cache
    app.dependency_overrides[get_oncall_service] = lambda: oncall
    return TestClient(app), oncall


def test_fallback_users_name_and_color():
    users = _fallback_users(_EMAILS)
    assert [(user.email, user.display_name, user.color) for user in users] == _EXPECTED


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
