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


def test_regie_skip_is_authorized_and_signalled():
    state = StateManager()
    app = create_regie_app(
        state_manager=state,
        killswitch_token="secret",
        on_clear=lambda: None,
    )
    client = TestClient(app)

    response = client.post(
        "/api/skip",
        headers={"X-Killswitch-Token": "secret"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "skip_requested"}
    assert state.consume_skip_request() is True


def test_killswitch_fanout_reaches_each_local_display():
    """Model the Companion fan-out to two independent Pi regie APIs."""
    displays = []
    for device_id in ("pi-primary", "pi-luma"):
        state = StateManager()
        cleared: list[str] = []
        events: list[str] = []
        app = create_regie_app(
            state_manager=state,
            killswitch_token="shared-secret",
            on_clear=lambda device_id=device_id: cleared.append(device_id),
            on_killswitch=lambda device_id=device_id: events.append(device_id),
        )
        displays.append((device_id, state, cleared, events, TestClient(app)))

    for device_id, state, cleared, events, client in displays:
        assert client.post("/api/killswitch").status_code == 401
        response = client.post(
            "/api/killswitch",
            headers={"X-Killswitch-Token": "shared-secret"},
        )
        assert response.json() == {"status": "killswitch_active"}
        assert state.snapshot().mode == "killswitched"
        assert state.snapshot().killswitch_timestamp is not None
        assert cleared == [device_id]
        assert events == [device_id]

    for _, state, _, _, client in displays:
        response = client.post(
            "/api/killswitch/reset",
            headers={"X-Killswitch-Token": "shared-secret"},
        )
        assert response.json() == {"status": "killswitch_reset"}
        assert state.snapshot().mode == "running"
        assert state.snapshot().killswitch_timestamp is not None
