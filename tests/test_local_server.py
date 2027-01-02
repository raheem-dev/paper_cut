import socket
import sys
import time
from pathlib import Path

import pytest

from paper_cut.config import LlamaCppProfile
from paper_cut.llm import LlmError
from paper_cut.local_server import LlamaServer

# Stands in for llama-server: answers /health with 503 for a moment, then 200, until stopped.
FAKE = """
import http.server, socketserver, sys, time
port = int(sys.argv[sys.argv.index("--port") + 1])
started = time.time()
if "--crash" in sys.argv:
    print("error: failed to load model")
    sys.exit(1)
class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if time.time() - started > 0.3 else 503)
        self.end_headers()
    def log_message(self, *args):
        pass
class Server(http.server.HTTPServer):
    server_bind = socketserver.TCPServer.server_bind  # without looking up the computer's name, which can be slow
Server(("127.0.0.1", port), Health).serve_forever()
"""


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def profile(**settings) -> LlamaCppProfile:
    return LlamaCppProfile(**{"provider": "llamacpp", "hf": "someone/some-model-GGUF", "context": 8192, **settings})


@pytest.fixture
def server(tmp_path):
    script = tmp_path / "fake_llama_server.py"
    script.write_text(FAKE)
    server = LlamaServer([sys.executable, str(script)], free_port(), tmp_path / "llama-server.log")
    yield server
    server.stop()


def test_the_command_line_comes_from_the_profile(tmp_path):
    server = LlamaServer("llama-server", 8080, tmp_path / "log")
    assert server.arguments(profile(kv_cache="q8_0", args=["--temp", "1"])) == [
        "llama-server", "-hf", "someone/some-model-GGUF", "--jinja", "-c", "8192", "-np", "1",
        "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "--temp", "1",
        "--host", "127.0.0.1", "--port", "8080"]
    local = LlamaCppProfile(provider="llamacpp", file="~/models/m.gguf", context=4096)
    assert server.arguments(local)[1:3] == ["-m", str(Path.home() / "models/m.gguf")]


def test_a_model_loads_then_is_ready_and_stops(server):
    server.start(profile())
    assert server.state == "starting"
    server.wait_ready(10)
    assert server.state == "ready"
    process = server._proc
    server.stop()
    assert server.state == "stopped" and process.poll() is not None
    with pytest.raises(LlmError, match="not running"):
        server.wait_ready(1)


def test_a_model_that_fails_to_load_reports_its_last_words(server):
    server.start(profile(args=["--crash"]))
    with pytest.raises(LlmError, match="failed to load model"):
        server.wait_ready(10)
    assert server.state == "failed" and str(server.log_path) in server.message


def test_a_missing_program_is_explained_and_a_busy_port_avoided(server, tmp_path):
    missing = LlamaServer(str(tmp_path / "no-such-program"), free_port(), tmp_path / "log")
    missing.start(profile())
    assert missing.state == "failed" and "was not found" in missing.message

    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        server.port = busy = taken.getsockname()[1]
        server.start(profile())
        assert server.port != busy
        server.wait_ready(10)


def test_a_log_that_cannot_be_written_is_explained(server, tmp_path):
    server.log_path = tmp_path  # a folder
    server.start(profile())
    assert server.state == "failed" and "Could not write" in server.message


def test_a_proxy_is_not_asked_about_the_local_server(server, monkeypatch):
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{free_port()}")  # nothing listens there
    monkeypatch.setattr("urllib.request._opener", None)  # it keeps the proxy settings of its first use
    server.start(profile())
    server.wait_ready(10)
    assert server.state == "ready"


def test_starting_another_model_replaces_the_first(server):
    server.start(profile())
    server.wait_ready(10)
    first = server._proc
    server.start(profile(context=4096))
    assert first.poll() is not None
    server.wait_ready(10)
    deadline = time.time() + 2
    while server.state != "ready" and time.time() < deadline:
        time.sleep(0.05)
    assert server.state == "ready"
