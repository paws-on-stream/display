from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock


@dataclass(slots=True)
class RuntimeState:
    mode: str = "running"
    pause_timestamp: datetime | None = None
    killswitch_timestamp: datetime | None = None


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
            )

    def pause(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "paused"
            self._state.pause_timestamp = datetime.now(tz=UTC)
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
            )

    def resume(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "running"
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
            )

    def activate_killswitch(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "killswitched"
            self._state.killswitch_timestamp = datetime.now(tz=UTC)
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
            )

    def reset_killswitch(self) -> RuntimeState:
        with self._lock:
            self._state.mode = "running"
            return RuntimeState(
                mode=self._state.mode,
                pause_timestamp=self._state.pause_timestamp,
                killswitch_timestamp=self._state.killswitch_timestamp,
            )
