import hashlib
import http.server
import io
import socketserver
import tarfile
import threading
from types import SimpleNamespace

import pytest

from paper_cut import catalog, downloads
from paper_cut.downloads import Cancelled, DownloadError, fetch, install_llama, model_file

DATA = bytes(range(256)) * 20_000  # 5 MB
SHA = hashlib.sha256(DATA).hexdigest()


@pytest.fixture
def site():
    """A local web server for one file. It notes the ranges asked for, and can break off."""
    seen = SimpleNamespace(ranges=[], data=DATA, stop_after=None, status=None)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked = self.headers.get("Range")
            seen.ranges.append(asked)
            if seen.status:
                return self.send_error(seen.status)
            start = int(asked.split("=")[1].rstrip("-")) if asked else 0
            body = seen.data[start:]
            self.send_response(206 if asked else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            stop, seen.stop_after = seen.stop_after, None
            self.wfile.write(body[:stop])

        def log_message(self, *args):
            pass

    class Server(http.server.ThreadingHTTPServer):
        server_bind = socketserver.TCPServer.server_bind  # without looking up the computer's name, which can be slow

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    seen.url = f"http://127.0.0.1:{server.server_address[1]}/file"
    yield seen
    server.shutdown()
    server.server_close()


def test_a_download_that_breaks_off_continues(site, tmp_path):
    site.stop_after = 2_000_000
    steps = []
    path = fetch(site.url, tmp_path / "f", len(DATA), SHA, steps.append)
    assert path.read_bytes() == DATA and steps[-1] == len(DATA)
    assert site.ranges[0] is None and site.ranges[1].startswith("bytes=")
    fetch(site.url, tmp_path / "f", len(DATA), SHA)
    assert len(site.ranges) == 2  # it is there, so nothing is downloaded again


def test_a_cancelled_download_continues_later(site, tmp_path):
    steps = []
    with pytest.raises(Cancelled):
        fetch(site.url, tmp_path / "f", len(DATA), SHA, steps.append, lambda: len(steps) >= 2)
    assert not (tmp_path / "f").exists()
    fetch(site.url, tmp_path / "f", len(DATA), SHA)
    assert site.ranges[-1] == f"bytes={steps[-1]}-" and (tmp_path / "f").read_bytes() == DATA


def test_a_damaged_refused_or_too_large_download_is_explained(site, tmp_path, monkeypatch):
    site.data = DATA[:-1] + b"!"
    with pytest.raises(DownloadError, match="damaged"):
        fetch(site.url, tmp_path / "f", len(DATA), SHA)
    assert list(tmp_path.iterdir()) == []  # neither the file nor its beginning is kept
    site.status = 404
    with pytest.raises(DownloadError, match="refused"):
        fetch(site.url, tmp_path / "f", len(DATA), SHA)
    monkeypatch.setattr(downloads.shutil, "disk_usage", lambda path: SimpleNamespace(free=1000))
    with pytest.raises(DownloadError, match="disk space"):
        fetch(site.url, tmp_path / "f", len(DATA), SHA)


def test_llama_cpp_is_unpacked_once(site, tmp_path, monkeypatch):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as t:
        info = tarfile.TarInfo("llama-x/llama-server")
        info.size, info.mode = 5, 0o755
        t.addfile(info, io.BytesIO(b"hello"))
    site.data = archive.getvalue()
    monkeypatch.setattr(downloads, "HOME", tmp_path)
    monkeypatch.setattr(downloads, "LLAMA_URL", site.url)
    monkeypatch.setattr(downloads, "LLAMA_FILES", {
        ("Linux", "x64"): ("a.tar.gz", len(site.data), hashlib.sha256(site.data).hexdigest())})
    program = install_llama("Linux", "x64")
    assert program.read_bytes() == b"hello" and program.parent.name == downloads.LLAMA_TAG
    assert install_llama("Linux", "x64") == program and len(site.ranges) == 1
    monkeypatch.setattr(downloads, "HOME", tmp_path / "empty")
    with pytest.raises(DownloadError, match="this kind of computer"):
        install_llama("Darwin", "x64")


def test_a_model_in_the_hugging_face_cache_is_used(tmp_path, monkeypatch):
    entry = catalog.Entry("a/b", "m.gguf", "rev", 3, "")
    monkeypatch.setattr(downloads, "HOME", tmp_path / "home")
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    folder = tmp_path / "models--a--b" / "snapshots" / "x"
    folder.mkdir(parents=True)
    (folder / "m.gguf").write_bytes(b"12")
    assert model_file(entry) is None  # not complete
    (folder / "m.gguf").write_bytes(b"123")
    assert model_file(entry) == folder / "m.gguf"
