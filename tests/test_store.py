from api.schemas import AOICreate
from api.store import DEMO_PASSWORD, seeded_store

import pytest


def test_seed_has_users_aois_incidents():
    s = seeded_store()
    assert {u.role for u in s.users.values()} == {"analyst", "responder", "decision_maker", "admin"}
    assert len(s.aois) == 3
    assert len(s.incidents) == 3
    assert all("DEMO" in i.summary and i.model.mock for i in s.incidents.values())


def test_password_check():
    s = seeded_store()
    assert s.check_password("analyst", DEMO_PASSWORD).role == "analyst"
    assert s.check_password("analyst", "wrong") is None
    assert s.check_password("nobody", DEMO_PASSWORD) is None


def test_responder_sees_only_assigned():
    s = seeded_store()
    resp = next(u for u in s.users.values() if u.role == "responder")
    analyst = next(u for u in s.users.values() if u.role == "analyst")
    assert len(s.list_aois(resp)) == 2
    assert len(s.list_aois(analyst)) == 3
    assert all(i.aoi_id in resp.aoi_ids for i in s.list_incidents(resp))


def test_incident_filters_and_order():
    s = seeded_store()
    a = next(u for u in s.users.values() if u.role == "analyst")
    incs = s.list_incidents(a)
    assert [i.detected_at for i in incs] == sorted((i.detected_at for i in incs), reverse=True)
    assert all(i.severity >= 2 for i in s.list_incidents(a, min_severity=2))


def test_bbox_validation():
    with pytest.raises(ValueError):
        AOICreate(name="bad", bbox=(10, 10, 5, 20))
