from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock


@dataclass(slots=True)
class RuntimeState:
    mode: str = "running"
    pause_timestamp: datetime | None = None
    killswitch_timestamp: datetime | None = None
    clear_requested: bool = False
    skip_requested: bool = False


class StateManager:
    def __init__(self):
        self._state = RuntimeState()
        self._lock = Lock()

    def snapshot(self) -> RuntimeState:
        with self._lock:
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=self._state.clear_requested,
                skip_requested=self._state.skip_requested,
            )

    def pause(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "paused"
            self._state.pause_timestamp = datetime.now(tz=UTC)
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=self._state.clear_requested,
                skip_requested=self._state.skip_requested,
            )

    def resume(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "running"
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=self._state.clear_requested,
                skip_requested=self._state.skip_requested,
            )

    def activate_killswitch(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "killswitched"
            self._state.killswitch_timestamp = datetime.now(tz=UTC)
            self._state.clear_requested = True
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=self._state.clear_requested,
                skip_requested=self._state.skip_requested,
            )

    def reset_killswitch(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "running"
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=self._state.clear_requested,
                skip_requested=self._state.skip_requested,
            )

    def request_clear(self) -> RuntimeState:
        with self._lock:
            self._state.clear_requested = True
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=True,
                skip_requested=self._state.skip_requested,
            )

    def consume_clear_request(self) -> bool:
        with self._lock:
            requested = self._state.clear_requested
            self._state.clear_requested = False
            return requested

    def request_skip(self) -> RuntimeState:
        with self._lock:
            self._state.skip_requested = True
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
                clear_requested=self._state.clear_requested,
                skip_requested=True,
            )

    def consume_skip_request(self) -> bool:
        with self._lock:
            requested = self._state.skip_requested
            self._state.skip_requested = False
            return requested
