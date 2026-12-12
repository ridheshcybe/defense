from datetime import datetime, timezone

from fastapi.testclient import TestClient

from api.main import create_app
from api.middleware import RateLimiter, TTLCache
from api.store import DEMO_PASSWORD, seeded_store


def test_rate_limiter_window():
    rl = RateLimiter(limit=2, window_s=10)
    assert rl.check("k", now=0) is None
    assert rl.check("k", now=1) is None
    assert rl.check("k", now=2) == 8
    assert rl.check("k", now=10.5) is None  # first hit expired


def test_rate_limit_returns_429_with_retry_after():
    c = TestClient(create_app(seeded_store(), limiter=RateLimiter(limit=3, window_s=60)))
    tok = c.post("/api/auth/login", json={"username": "analyst", "password": DEMO_PASSWORD}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    codes = [c.get("/api/me", headers=h).status_code for _ in range(3)]
    assert codes == [200, 200, 200]  # the token has its own bucket (login used the IP bucket)
    r = c.get("/api/me", headers=h)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "rate_limited" and int(r.headers["Retry-After"]) >= 1
    assert c.get("/api/health").status_code == 200  # health is never limited


def test_request_id_header(client):
    r = client.get("/api/health", headers={"X-Request-ID": "abc"})
    assert r.headers["X-Request-ID"] == "abc"
    assert client.get("/api/health").headers["X-Request-ID"]


def test_ttl_cache():
    c = TTLCache(maxsize=2, ttl_s=60)
    c.set("a", 1), c.set("b", 2), c.set("c", 3)
    assert c.get("a") is None and c.get("c") == 3
    assert TTLCache.key({"x": 1, "y": 2}) == TTLCache.key({"y": 2, "x": 1})


def test_identical_predict_is_cached_without_duplicate_incident(client, auth):
    a = auth("analyst")
    now = datetime.now(timezone.utc).isoformat()
    body = {"aoi_id": "aoi_0002", "observations": [
        {"modality": "TXT", "captured_at": now, "text": "river flood, streets submerged"},
        {"modality": "MS", "captured_at": now}, {"modality": "RGB", "captured_at": now},
    ]}
    before = len(client.get("/api/incidents", headers=a).json())
    p1 = client.post("/api/inference/predict", headers=a, json=body).json()
    p2 = client.post("/api/inference/predict", headers=a, json=body).json()
    assert p1 == p2
    after = len(client.get("/api/incidents", headers=a).json())
    assert after - before == (1 if p1.get("incident_id") else 0)
