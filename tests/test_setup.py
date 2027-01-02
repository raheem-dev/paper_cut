import json
import logging
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from types import SimpleNamespace

import anthropic
import httpx
import httpx2
import openai
import pytest
from fastapi.testclient import TestClient
from google import genai
from google.genai import errors as gemini_errors

from paper_cut import catalog, leaderboard, llm, setup
from paper_cut.app import create_app
from paper_cut.config import default_config
from paper_cut.hardware import Computer
from paper_cut.models import build_models
from paper_cut.store import Store

KEY = "sk-secret-123"
REAL_IN_SECRET_SERVICE = llm._in_secret_service


def mac(memory):
    return Computer("Darwin", "arm64", "Apple M4", memory, "Apple M4", memory * 2 / 3, 500)


def pc(gpu_memory, disk=500):
    return Computer("Windows", "x64", "Intel", 32, "NVIDIA" if gpu_memory else None, gpu_memory, disk)


@pytest.fixture(autouse=True)
def keyring(monkeypatch, tmp_path):
    """A keyring in memory, no keys in the environment, and nothing downloaded."""
    saved = {}
    monkeypatch.setattr("keyring.set_password", lambda service, user, key: saved.update({user: key}))
    monkeypatch.setattr("keyring.get_password", lambda service, user: saved.get(user))
    monkeypatch.setattr(llm, "_in_mac_keychain", lambda provider: False)
    monkeypatch.setattr(llm, "_in_secret_service", lambda provider: None)
    monkeypatch.setattr(llm, "_entered_keys", {})
    for company in llm.COMPANIES.values():
        monkeypatch.delenv(company.env, raising=False)
    monkeypatch.setattr(leaderboard, "HOME", tmp_path)
    monkeypatch.setattr(leaderboard, "model_file", lambda entry: None)
    return saved


def app(tmp_path, computer, quit=None):
    models = build_models(default_config(), tmp_path / "log")
    models.extra.update(models.llms)
    models.chosen = False
    return TestClient(create_app(Store(tmp_path), models, computer, quit), base_url="http://localhost"), models


def model(name, score=None, downloads=0, size=5):
    return {"name": name, "label": name.title(), "score": score, "downloads": downloads, "repo": f"a/{name}-GGUF",
            "file": f"{name}-Q4_K_M.gguf", "size": size * 10**9, "sha256": "", "page": f"https://huggingface.co/a/{name}-GGUF"}


def names(client):
    return [m["name"] for m in client.get("/api/setup/free").json()["models"]]


def test_the_page_offers_five_models_of_each_company(tmp_path):
    client, _ = app(tmp_path, mac(16))
    page = client.get("/api/setup").json()
    assert page["needed"]
    assert [(c["name"], len(c["models"]), c["has_key"]) for c in page["companies"]] == [
        ("Claude", 5, False), ("OpenAI", 5, False), ("Gemini", 5, False)]
    assert page["companies"][0]["models"][0] == {
        "name": "claude-opus-5-6", "label": "Claude Opus 5.6", "prices": [4.0, 20.0]}


def test_a_choice_ends_the_welcome_page_and_a_cancelled_download_brings_it_back(tmp_path, monkeypatch):
    (tmp_path / "models.json").write_text(json.dumps([model("small")]))
    client, models = app(tmp_path, mac(24))
    monkeypatch.setattr(models.server, "start", lambda profile: setattr(models.server, "state", "downloading"))
    assert names(client) == ["small"] and client.get("/api/models").json()["chosen"] is False
    assert client.post("/api/models/small").json()["state"] == "downloading"
    assert client.get("/api/models").json()["chosen"] and Store(tmp_path).settings() == {"model": "small"}
    assert client.post("/api/setup/cancel").json()["chosen"] is False
    assert Store(tmp_path).settings() == {"model": None}


def fake_check(monkeypatch, status=200):
    """Make every company answer a key check with *status* (None: no connection)."""
    def client(sdk_error, connection_error):
        def lookup(model=None, **_):
            if status is None:
                raise connection_error
            if status != 200:
                raise sdk_error
        return lambda **settings: SimpleNamespace(models=SimpleNamespace(retrieve=lookup, get=lookup))
    for sdk, http, name in ((openai, httpx, "OpenAI"), (anthropic, httpx2, "Anthropic")):
        request = http.Request("GET", "https://api.example.com")
        monkeypatch.setattr(sdk, name, client(
            sdk.APIStatusError(f"Wrong key {KEY}", response=http.Response(status or 500, request=request), body=None),
            sdk.APIConnectionError(request=request)))
    code, text = (400, f"API_KEY_INVALID {KEY}") if status == 401 else (status or 500, "")
    monkeypatch.setattr(genai, "Client", client(gemini_errors.APIError(code, {"message": text}), httpx2.ConnectError("")))


@pytest.mark.parametrize("provider", ["anthropic", "openai", "gemini"])
def test_a_key_is_checked_and_saved_for_its_company_and_never_shown(tmp_path, monkeypatch, caplog, capfd, keyring, provider):
    caplog.set_level(logging.DEBUG)
    client, _ = app(tmp_path, pc(0))
    fake_check(monkeypatch)
    answer = client.post(f"/api/keys/{provider}", json={"key": f" {KEY}\n"})
    assert answer.json() == {"saved": True} and keyring == {f"{provider}_api_key": KEY}
    page = client.get("/api/setup")
    assert [c["provider"] for c in page.json()["companies"] if c["has_key"]] == [provider]
    out = capfd.readouterr()
    assert KEY not in answer.text + page.text + caplog.text + out.out + out.err


@pytest.mark.parametrize("provider", ["anthropic", "openai", "gemini"])
@pytest.mark.parametrize(("status", "message"), [
    (401, "did not accept"), (404, "cannot use"), (500, "Try again later"), (None, "Could not reach")])
def test_a_key_that_fails_its_check_is_not_saved(tmp_path, monkeypatch, keyring, provider, status, message):
    client, _ = app(tmp_path, pc(0))
    fake_check(monkeypatch, status)
    answer = client.post(f"/api/keys/{provider}", json={"key": KEY})
    assert answer.status_code == 422 and message in answer.text and KEY not in answer.text
    assert not keyring and not any(c["has_key"] for c in client.get("/api/setup").json()["companies"])


def test_googles_own_sdk_reports_a_wrong_key(monkeypatch):
    class Google(BaseHTTPRequestHandler):
        def do_GET(self):
            answer = json.dumps({"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT",
                                           "details": [{"reason": "API_KEY_INVALID"}]}}).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        server_bind = TCPServer.server_bind  # without looking up the computer's name, which can be slow

    server = Server(("127.0.0.1", 0), Google)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.server_address[1]}")
    try:
        assert setup._check("gemini", KEY, "gemini-helium") == 401
    finally:
        server.shutdown()
        server.server_close()


def test_odd_keys_unknown_companies_and_a_missing_keyring(tmp_path, monkeypatch):
    client, _ = app(tmp_path, pc(0))
    fake_check(monkeypatch)
    assert client.post("/api/keys/openai", json={"key": "two words"}).status_code == 422
    assert client.post("/api/keys/nobody", json={"key": KEY}).status_code == 404

    def no_keyring(*args):
        raise RuntimeError("no keyring")
    monkeypatch.setattr("keyring.set_password", no_keyring)
    assert client.post("/api/keys/openai", json={"key": KEY}).json() == {"saved": False}
    assert llm.resolve_key("openai") == KEY and llm.resolve_key("gemini") is None  # until the app closes


def test_a_key_in_the_mac_keychain_is_shown_without_reading_it(tmp_path, monkeypatch):
    read = []
    monkeypatch.setattr("keyring.get_password", lambda service, user: read.append(user))
    monkeypatch.setattr(llm, "_in_mac_keychain", lambda provider: provider == "openai")
    client, _ = app(tmp_path, mac(16))
    page = client.get("/api/setup").json()
    assert [c["provider"] for c in page["companies"] if c["has_key"]] == ["openai"]
    assert "gpt-6-luna" in [m["name"] for m in client.get("/api/models").json()["models"]]
    assert "openai_api_key" not in read


def test_a_locked_linux_keyring_is_not_opened_to_look_for_a_key(tmp_path, monkeypatch):
    read = []
    monkeypatch.setattr("keyring.get_password", lambda service, user: read.append(user))
    monkeypatch.setattr(llm, "_in_secret_service", lambda provider: provider == "gemini")
    client, _ = app(tmp_path, pc(0))
    assert [c["provider"] for c in client.get("/api/setup").json()["companies"] if c["has_key"]] == ["gemini"]
    assert not read
    assert llm.resolve_key("openai") is None and not read  # a key that is not there is not read
    llm.resolve_key("gemini")
    assert read == ["gemini_api_key"]


@pytest.mark.skipif(sys.platform != "linux", reason="secretstorage is installed only on Linux")
def test_the_linux_keyring_is_searched_by_the_names_of_its_entries(monkeypatch):
    import keyring
    import secretstorage
    from keyring.backends import SecretService

    searched = []
    monkeypatch.setattr(llm.sys, "platform", "linux")
    monkeypatch.setattr(keyring, "get_keyring", lambda: SecretService.Keyring())
    monkeypatch.setattr(secretstorage, "dbus_init", lambda: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(secretstorage, "search_items", lambda connection, attributes: (
        searched.append(attributes) or iter(["item"] if attributes["username"] == "openai_api_key" else [])))
    real = REAL_IN_SECRET_SERVICE
    assert real("openai") is True and real("anthropic") is False
    assert searched[0] == {"service": "keys", "username": "openai_api_key"}
    monkeypatch.setattr(keyring, "get_keyring", lambda: object())  # another keyring: it cannot tell
    assert real("openai") is None
    monkeypatch.setattr(llm.sys, "platform", "win32")
    assert real("openai") is None


def test_the_menu_shows_paid_models_only_with_a_key(tmp_path, monkeypatch):
    client, models = app(tmp_path, pc(0))
    menu = lambda: [m["name"] for m in client.get("/api/models").json()["models"]]
    assert menu() == ["claude-opus-5-6"]  # the current one
    models.extra.discard("gpt-6-luna")  # named in a config file
    assert menu() == ["claude-opus-5-6", "gpt-6-luna"]
    fake_check(monkeypatch)
    client.post("/api/keys/gemini", json={"key": KEY})
    assert len(menu()) == 7


def test_the_app_can_be_stopped_from_its_page_only(tmp_path):
    stopped = []
    client, _ = app(tmp_path, pc(0), quit=lambda: stopped.append(1))
    assert client.post("/api/quit", headers={"Origin": "https://evil.example"}).status_code == 403
    assert not stopped
    assert client.post("/api/quit").status_code == 202 and stopped


def test_at_most_ten_free_models_scored_ones_first_then_the_most_downloaded(tmp_path, monkeypatch):
    found = [model(f"m{n}", downloads=n) for n in range(12)] + [
        model("low", score=3.3), model("best", score=30.6, size=17), model("gpt-6-luna", score=99)]
    (tmp_path / "models.json").write_text(json.dumps(found))
    client, models = app(tmp_path, mac(24))
    models.extra.discard("gpt-6-luna")  # a name that the config has is left alone
    assert client.post("/api/models/best").status_code == 404  # not looked up yet
    assert names(client) == ["best", "low", "m11", "m10", "m9", "m8", "m7", "m6", "m5", "m4"]
    best = client.get("/api/setup/free").json()["models"][0]
    assert (best["score"], best["slow"], best["downloaded"], best["size"]) == (31, True, False, "17 GB")
    # A model that is on this computer always has a place.
    monkeypatch.setattr(leaderboard, "model_file", lambda entry: tmp_path if entry.file.startswith("m0-") else None)
    assert names(client) == ["best", "low", "m11", "m10", "m9", "m8", "m7", "m6", "m5", "m0"]
    started = []
    monkeypatch.setattr(models.server, "start", started.append)
    assert client.post("/api/models/best").json()["current"] == "best"
    assert catalog.FOUND[started[0].hf].file == "best-Q4_K_M.gguf"
    # After a restart: the chosen model, and those on this computer.
    assert set(leaderboard.downloaded("best")) == {"best", "m0"}
    assert set(leaderboard.downloaded(None)) == {"m0"}


def test_a_downloaded_model_stays_when_it_leaves_the_leaderboard(tmp_path, monkeypatch):
    path = tmp_path / "models.json"
    path.write_text(json.dumps([model("mine"), model("gone")]))
    monkeypatch.setattr(leaderboard, "DAY", -1)  # the list is always old
    monkeypatch.setattr(leaderboard, "_look_up", lambda web, computer: [model("new")])
    monkeypatch.setattr(leaderboard, "model_file", lambda entry: path if entry.file.startswith("mine") else None)
    assert [m["name"] for m in leaderboard.find(mac(24))] == ["new", "mine"]


def test_a_leaderboard_that_cannot_be_read_is_explained(tmp_path, monkeypatch):
    def look_up(web, computer):
        raise ValueError("the page layout has changed")
    monkeypatch.setattr(leaderboard, "HOME", tmp_path)
    monkeypatch.setattr(leaderboard, "_look_up", look_up)
    client, _ = app(tmp_path, mac(24))
    answer = client.get("/api/setup/free")
    assert answer.status_code == 502 and "not available" in answer.text


def test_a_found_model_is_downloaded_in_the_version_that_was_looked_up():
    def answer(request):
        path = request.url.path
        if path == "/api/models":
            return httpx.Response(200, json=[{"id": "unsloth/a-GGUF", "downloads": 7}])
        if path.endswith("/tree/abc123"):
            return httpx.Response(200, json=[{"path": "a-Q4_K_M.gguf", "size": 10**9, "lfs": {"oid": "f00"}}])
        assert request.url.params.get_list("expand[]") == ["gguf", "sha"]
        return httpx.Response(200, json={"sha": "abc123", "gguf": {"context_length": 131072, "total": 4 * 10**9}})
    found = leaderboard._copy(httpx.Client(transport=httpx.MockTransport(answer)), "maker/a", 16)
    entry = leaderboard.entry(found)
    assert (entry.revision, entry.sha256) == ("abc123", "f00")
    del found["revision"]  # saved by an earlier version
    assert leaderboard.entry(found).revision == "main"


@pytest.mark.parametrize(("status", "answer"), [(404, 200), (429, 502)])
def test_a_busy_website_does_not_leave_a_short_list_behind(tmp_path, monkeypatch, status, answer):
    def get(web, url, **params):
        return httpx.Response(status, request=httpx.Request("GET", url)).raise_for_status()
    monkeypatch.setattr(leaderboard, "HOME", tmp_path)
    monkeypatch.setattr(leaderboard, "_get", get)
    monkeypatch.setattr(leaderboard, "_board", lambda web: [
        {"isOpenWeights": True, "intelligenceIndex": 5, "parameters": 4, "release": {"slug": "a", "name": "A"}}])
    client, _ = app(tmp_path, mac(24))
    assert client.get("/api/setup/free").status_code == answer
    assert (tmp_path / "models.json").exists() == (status == 404)
