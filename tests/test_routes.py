def test_aoi_crud_and_rbac(client, auth):
    a = auth("analyst")
    assert len(client.get("/api/aois", headers=a).json()) == 3
    r = client.post("/api/aois", headers=a, json={"name": "New", "bbox": [1, 1, 2, 2]})
    assert r.status_code == 201
    aoi_id = r.json()["id"]
    assert client.get(f"/api/aois/{aoi_id}", headers=a).json()["name"] == "New"

    # responder can't create, and can't see unassigned AOIs
    resp = auth("responder")
    assert client.post("/api/aois", headers=resp, json={"name": "x", "bbox": [1, 1, 2, 2]}).status_code == 403
    assert client.get(f"/api/aois/{aoi_id}", headers=resp).status_code == 404
    assert len(client.get("/api/aois", headers=resp).json()) == 2


def test_aoi_validation_envelope(client, auth):
    r = client.post("/api/aois", headers=auth("admin"), json={"name": "bad", "bbox": [5, 5, 1, 1]})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_incidents_list_filter_patch(client, auth):
    a = auth("analyst")
    incs = client.get("/api/incidents", headers=a).json()
    assert len(incs) == 3
    assert all(i["severity"] >= 3 for i in client.get("/api/incidents?min_severity=3", headers=a).json())
    inc_id = incs[0]["id"]
    r = client.patch(f"/api/incidents/{inc_id}", headers=a, json={"status": "acknowledged"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"
    # decision makers are read-only
    r = client.patch(f"/api/incidents/{inc_id}", headers=auth("decision_maker"), json={"status": "resolved"})
    assert r.status_code == 403
    assert client.get("/api/incidents/nope", headers=a).status_code == 404


def test_models_endpoint(client, auth):
    m = client.get("/api/models", headers=auth("decision_maker")).json()
    assert m[0]["mock"] is True and m[0]["data"] == "none"
