import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from api.store import DEMO_PASSWORD, seeded_store

USERNAMES = {"analyst": "analyst", "responder": "responder", "decision_maker": "manager", "admin": "admin"}


@pytest.fixture
def client():
    return TestClient(create_app(seeded_store()))


@pytest.fixture
def auth(client):
    """auth('analyst') -> headers dict with a bearer token for that role."""

    def _auth(role: str) -> dict:
        r = client.post("/api/auth/login", json={"username": USERNAMES[role], "password": DEMO_PASSWORD})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    return _auth
