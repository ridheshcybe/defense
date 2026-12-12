import pytest
from starlette.websockets import WebSocketDisconnect


def _token(auth, role):
    return auth(role)["Authorization"][7:]


def test_ws_rejects_bad_token(client):
    with pytest.raises(WebSocketDisconnect) as e:
        with client.websocket_connect("/ws/incidents?token=bad") as ws:
            ws.receive_json()
    assert e.value.code == 4401


def test_ws_receives_incident_updates(client, auth):
    h = auth("analyst")
    inc_id = client.get("/api/incidents", headers=h).json()[0]["id"]
    with client.websocket_connect(f"/ws/incidents?token={_token(auth, 'decision_maker')}") as ws:
        assert ws.receive_json()["type"] == "hello"
        client.patch(f"/api/incidents/{inc_id}", headers=h, json={"status": "acknowledged"})
        ev = ws.receive_json()
        assert ev["type"] == "incident.updated" and ev["data"]["id"] == inc_id
        assert ev["data"]["status"] == "acknowledged"


def test_ws_responder_only_gets_assigned_aois(client, auth):
    h = auth("analyst")
    incs = client.get("/api/incidents", headers=h).json()
    other = next(i for i in incs if i["aoi_id"] == "aoi_0003")  # not assigned to responder
    mine = next(i for i in incs if i["aoi_id"] == "aoi_0001")
    with client.websocket_connect(f"/ws/incidents?token={_token(auth, 'responder')}") as ws:
        ws.receive_json()
        client.patch(f"/api/incidents/{other['id']}", headers=h, json={"status": "acknowledged"})
        client.patch(f"/api/incidents/{mine['id']}", headers=h, json={"status": "acknowledged"})
        assert ws.receive_json()["data"]["id"] == mine["id"]
