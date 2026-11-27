"""Type stubs for OpenMV/MicroPython's ``machine`` module (editor only)."""

from typing import Any, Optional


class UART:
    def __init__(
        self,
        id: int,
        baudrate: int = 115200,
        bits: int = 8,
        parity: Optional[int] = None,
        stop: int = 1,
        timeout: int = 0,
        **kwargs: Any,
    ) -> None: ...

    def write(self, data: Any) -> int: ...
    def read(self, nbytes: Optional[int] = None) -> Optional[bytes]: ...
    def any(self) -> int: ...


class Pin:
    IN: int
    OUT: int
    OPEN_DRAIN: int
    PULL_UP: int
    PULL_DOWN: int

    def __init__(self, id: Any, mode: int = -1, **kwargs: Any) -> None: ...
    def value(self, value: Optional[int] = None) -> int: ...
    def on(self) -> None: ...
    def off(self) -> None: ...


class LED:
    def __init__(self, id: Any) -> None: ...
    def on(self) -> None: ...
    def off(self) -> None: ...
