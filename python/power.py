"""Is this Mac struggling right now? Then Cora does only what cannot wait: the
recording. Asked of macOS directly (no program is started to find out).

    strain() -> None | "low_battery" | "slowed" | "hot"
"""
from __future__ import annotations

import ctypes
import math
import os
import time
from functools import lru_cache
from typing import Callable, Optional

HOT = 2             # macOS's heat level: 0 none, 1 warm, 2 it slows the Mac down
SLOW_BELOW = 70     # % of full speed macOS allows the processor (a weak charger, an empty battery, heat)
LOW_BATTERY = 20    # % left, on battery
LOW_CHARGING = 10   # % left, plugged in: the charger has not caught up yet
ASK_EVERY_S = 10.0
CALM_S = 60.0       # work comes back once the Mac has been fine for this long


def judge(heat: int, speed: Optional[int], battery: Optional[int], plugged_in: bool) -> Optional[str]:
    if battery is not None and battery <= (LOW_CHARGING if plugged_in else LOW_BATTERY):
        return "low_battery"
    if speed is not None and speed < SLOW_BELOW:
        return "slowed"
    return "hot" if heat >= HOT else None


def strain() -> Optional[str]:
    simulated = os.environ.get("CORA_STRAIN")   # test seam: low_battery, slowed, hot or none
    if simulated:
        return None if simulated == "none" else simulated
    return judge(heat_level(), speed_limit(), *battery())


class Rest:
    """Why heavy work should rest now, or None. Starts at once, ends after CALM_S."""

    def __init__(self, ask: Callable[[], Optional[str]] = strain, clock: Callable[[], float] = time.monotonic) -> None:
        self.ask, self.clock, self.asked, self.last, self.reason = ask, clock, -math.inf, -math.inf, None

    def why(self) -> Optional[str]:
        now = self.clock()
        if now - self.asked >= ASK_EVERY_S:
            self.asked = now
            if reason := self.ask():
                self.last, self.reason = now, reason
        return self.reason if now - self.last < CALM_S else None


# ---- macOS -----------------------------------------------------------------------

@lru_cache(maxsize=1)
def _heat() -> Callable[[], int]:
    try:
        system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        token, state = ctypes.c_int(), ctypes.c_uint64()
        if system.notify_register_check(b"com.apple.system.thermalpressurelevel", ctypes.byref(token)) != 0:
            return lambda: 0
        return lambda: state.value if system.notify_get_state(token, ctypes.byref(state)) == 0 else 0
    except (OSError, AttributeError):
        return lambda: 0


def heat_level() -> int:
    """0 where it cannot be read."""
    return _heat()()


@lru_cache(maxsize=1)
def _iokit():
    try:
        cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        io = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        cf.CFStringCreateWithCString.restype = cf.CFDictionaryGetValue.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        cf.CFDictionaryGetValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cf.CFNumberGetValue.argtypes = [ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        io.IOPSGetTimeRemainingEstimate.restype = ctypes.c_double
        return cf, io, cf.CFStringCreateWithCString(None, b"CPU_Speed_Limit", 0x08000100)
    except (OSError, AttributeError):
        return None


def speed_limit() -> Optional[int]:
    """None where macOS does not say (Apple Silicon: the heat level covers it)."""
    if (kit := _iokit()) is None:
        return None
    cf, io, key = kit
    status = ctypes.c_void_p()
    if io.IOPMCopyCPUPowerStatus(ctypes.byref(status)) != 0 or not status.value:
        return None
    try:
        number, value = cf.CFDictionaryGetValue(status, key), ctypes.c_int32()
        return value.value if number and cf.CFNumberGetValue(number, 3, ctypes.byref(value)) else None
    finally:
        cf.CFRelease(status)


def battery() -> tuple[Optional[int], bool]:
    """(percent left or None, plugged in)."""
    if (kit := _iokit()) is None:
        return None, True
    _, io, _ = kit
    percent, charging, full = ctypes.c_int(), ctypes.c_ubyte(), ctypes.c_ubyte()
    plugged_in = io.IOPSGetTimeRemainingEstimate() == -2.0   # kIOPSTimeRemainingUnlimited
    if io.IOPSGetPercentRemaining(ctypes.byref(percent), ctypes.byref(charging), ctypes.byref(full)) != 0:
        return None, plugged_in
    return percent.value, plugged_in
