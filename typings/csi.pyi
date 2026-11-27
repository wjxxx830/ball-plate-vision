"""Type stubs for OpenMV's ``csi`` module (editor/Pylance only).

This file is never copied to the camera; it only teaches VS Code that
``import csi`` is valid and gives the methods used by this project.
"""

from typing import Any, Optional, Tuple

RGB565: int
GRAYSCALE: int
BINARY: int
BAYER: int
YUV422: int
JPEG: int

QQVGA: int
QVGA: int
VGA: int
HD: int


class CSI:
    def __init__(
        self,
        cid: int = -1,
        delays: bool = True,
        fflush: bool = True,
        stream: Optional[bool] = None,
    ) -> None: ...

    def reset(self, hard: bool = True) -> None: ...
    def pixformat(self, value: Optional[int] = None) -> Optional[int]: ...
    def framesize(self, value: Optional[Any] = None) -> Optional[Any]: ...
    def framebuffers(self, count: Optional[int] = None) -> Optional[int]: ...
    def snapshot(
        self,
        time: int = -1,
        frames: int = -1,
        blocking: bool = True,
        image: Optional[Any] = None,
    ) -> Any: ...

    def auto_gain(
        self,
        enable: bool,
        gain_db: Optional[float] = None,
        ceiling: Optional[float] = None,
    ) -> None: ...
    def gain_db(self) -> float: ...
    def auto_exposure(
        self,
        enable: bool,
        exposure_us: Optional[int] = None,
    ) -> None: ...
    def exposure_us(self) -> int: ...
    def auto_whitebal(
        self,
        enable: bool,
        rgb_gain_db: Optional[Tuple[float, float, float]] = None,
    ) -> None: ...
    def rgb_gain_db(self) -> Tuple[float, float, float]: ...

    def width(self) -> int: ...
    def height(self) -> int: ...
    def cid(self) -> int: ...
    def flush(self) -> None: ...
    def readable(self) -> bool: ...
