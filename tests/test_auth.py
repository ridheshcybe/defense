from api.auth import issue_token, verify_token
from api.schemas import User


def test_login_and_me(client, auth):
    r = client.get("/api/me", headers=auth("responder"))
    assert r.status_code == 200
    assert r.json()["role"] == "responder"


def test_bad_password(client):
    r = client.post("/api/auth/login", json={"username": "analyst", "password": "nope"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "bad_credentials"


def test_missing_and_tampered_token(client, auth):
    assert client.get("/api/me").json()["error"]["code"] == "unauthenticated"
    h = auth("analyst")
    bad = {"Authorization": h["Authorization"][:-2] + "xx"}
    r = client.get("/api/me", headers=bad)
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_token"


def test_expired_token():
    u = User(id="u", username="u", name="u", role="admin")
    assert verify_token(issue_token(u, ttl_s=-1)) is None
    assert verify_token(issue_token(u))["role"] == "admin"
