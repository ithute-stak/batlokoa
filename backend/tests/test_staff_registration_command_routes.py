from fastapi.testclient import TestClient
from backend.app.main import app
from backend.app import staff_registration_command_routes as command


def test_production_registration_is_mounted_but_disabled(monkeypatch):
    async def forbidden(*args, **kwargs):
        raise AssertionError("Disabled endpoint must not forward")
    monkeypatch.setattr(command, "forward_registration_request", forbidden)
    with TestClient(app) as client:
        response = client.post("/api/v1/staff/clients/register", content=b"invalid-json")
    assert response.status_code == 503
    assert response.json() == {"code": "REGISTRATION_UNAVAILABLE"}
    assert response.headers["cache-control"] == "no-store"
