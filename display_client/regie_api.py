from collections.abc import Callable

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from display_client.state import StateManager


class ActionResponse(BaseModel):
    status: str


def create_regie_app(
    *,
    state_manager: StateManager,
    killswitch_token: str,
    on_clear: Callable[[], None],
    health_provider: Callable[[], dict] | None = None,
    on_killswitch: Callable[[], None] | None = None,
) -> FastAPI:
    app = FastAPI(title="Display Regie API")

    def _authorize(token_header: str | None) -> None:
        if token_header != killswitch_token:
            raise HTTPException(status_code=401, detail="Invalid killswitch token")

    @app.get("/health")
    def health():
        details = health_provider() if health_provider else {}
        return {"status": "ok", **details}

    @app.get("/readiness")
    def readiness():
        details = health_provider() if health_provider else {}
        ready = bool(details.get("renderer_ready", True))
        if not ready:
            raise HTTPException(status_code=503, detail="Renderer is not ready")
        return {"status": "ready", **details}

    @app.post("/api/killswitch", response_model=ActionResponse)
    def activate_killswitch(x_killswitch_token: str = Header(default=None)):
        _authorize(x_killswitch_token)
        state_manager.activate_killswitch()
        if on_killswitch:
            on_killswitch()
        on_clear()
        return ActionResponse(status="killswitch_active")

    @app.post("/api/killswitch/reset", response_model=ActionResponse)
    def reset_killswitch(x_killswitch_token: str = Header(default=None)):
        _authorize(x_killswitch_token)
        state_manager.reset_killswitch()
        return ActionResponse(status="killswitch_reset")

    @app.post("/api/pause", response_model=ActionResponse)
    def pause(x_killswitch_token: str = Header(default=None)):
        _authorize(x_killswitch_token)
        state_manager.pause()
        return ActionResponse(status="paused")

    @app.post("/api/resume", response_model=ActionResponse)
    def resume(x_killswitch_token: str = Header(default=None)):
        _authorize(x_killswitch_token)
        state_manager.resume()
        return ActionResponse(status="running")

    @app.post("/api/clear", response_model=ActionResponse)
    def clear(x_killswitch_token: str = Header(default=None)):
        _authorize(x_killswitch_token)
        state_manager.request_clear()
        on_clear()
        return ActionResponse(status="cleared")

    @app.post("/api/skip", response_model=ActionResponse)
    def skip(x_killswitch_token: str = Header(default=None)):
        _authorize(x_killswitch_token)
        state_manager.request_skip()
        return ActionResponse(status="skip_requested")

    return app
