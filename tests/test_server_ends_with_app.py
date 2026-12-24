"""The local server goes away with the app that started it, even when the app was killed."""
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "python" / "server.py"


def test_a_killed_app_does_not_leave_its_server_on_the_port(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    start = f"import os, subprocess, sys, time; os.environ['CORA_APP_PID'] = str(os.getpid()); print(subprocess.Popen([sys.executable, {str(SERVER)!r}, '--port', '{port}'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid, flush=True); time.sleep(60)"
    env = {**os.environ, "VOICECOACH_API_TOKEN": "t" * 64, "VOICECOACH_DATA_DIR": str(tmp_path)}
    app = subprocess.Popen([sys.executable, "-c", start], env=env, stdout=subprocess.PIPE, text=True)
    server = int(app.stdout.readline())

    def listening():
        with socket.socket() as s:
            return s.connect_ex(("127.0.0.1", port)) == 0

    def wait_for(want, seconds):
        end = time.time() + seconds
        while listening() != want and time.time() < end:
            time.sleep(0.1)
        return listening() == want
    try:
        assert wait_for(True, 30)
        app.kill()
        app.wait()
        assert wait_for(False, 10)
    finally:
        app.kill()
        try:
            os.kill(server, signal.SIGKILL)
        except ProcessLookupError:
            pass
