from fastapi.testclient import TestClient

from display_client.regie_api import create_regie_app
from display_client.state import StateManager


def test_regie_api_requires_token():
    state = StateManager()
    app = create_regie_app(
        state_manager=state,
        killswitch_token="secret",
        on_clear=lambda: None,
    )
    client = TestClient(app)
    response = client.post("/api/pause")
    assert response.status_code == 401


def test_regie_pause_resume_flow():
    state = StateManager()
    app = create_regie_app(
        state_manager=state,
        killswitch_token="secret",
        on_clear=lambda: None,
    )
    client = TestClient(app)
    headers = {"X-Killswitch-Token": "secret"}
    pause_resp = client.post("/api/pause", headers=headers)
    assert pause_resp.status_code == 200
    assert state.snapshot().mode == "paused"

    resume_resp = client.post("/api/resume", headers=headers)
    assert resume_resp.status_code == 200
    assert state.snapshot().mode == "running"


def test_regie_health_and_clear_are_signalled():
    state = StateManager()
    app = create_regie_app(
        state_manager=state,
        killswitch_token="secret",
        on_clear=lambda: None,
        health_provider=lambda: {"renderer_ready": True, "theme": "east13"},
    )
    client = TestClient(app)

    assert client.get("/health").json()["theme"] == "east13"
    response = client.post(
        "/api/clear",
        headers={"X-Killswitch-Token": "secret"},
    )
    assert response.status_code == 200
    assert state.consume_clear_request() is True
