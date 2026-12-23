"""Which Recordings this service is processing, or has waiting for the one
before to finish. In memory: a run does not outlive the process, so nothing is
left saying "processing" after a crash or a restart."""
from __future__ import annotations

import threading
from contextlib import contextmanager

_ids: set[str] = set()
_lock = threading.Lock()


class AlreadyProcessing(ValueError):
    pass


@contextmanager
def running(recording_id: str):
    with _lock:
        if recording_id in _ids:
            raise AlreadyProcessing(recording_id)
        _ids.add(recording_id)
    try:
        yield
    finally:
        with _lock:
            _ids.discard(recording_id)


def is_running(recording_id: str) -> bool:
    return recording_id in _ids
