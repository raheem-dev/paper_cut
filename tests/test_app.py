import json
import shutil
import threading

import pytest
from fastapi.testclient import TestClient
from pdfs import make_pdf as draw_pdf

from paper_cut.app import create_app
from paper_cut.config import default_config
from paper_cut.llm import LlmError
from paper_cut.models import Models, build_models
from paper_cut.store import Store

LOREM = "This sentence is long enough to count as ordinary text in a paper about matching. " * 3


class FakeLLM:
    """Answers like the model would, and records what it was asked."""

    def __init__(self):
        self.calls = []
        self.error = None
        self.starts = ("b1", "b3")

    def stream(self, pdf, blocks, messages, on_usage, schema=None):
        self.calls.append(messages)
        if self.error:
            raise LlmError(self.error)
        if "JSON schema" in messages[0]["content"]:
            answer = json.dumps({"title": "A Paper", "problem": "P", "claim": "C", "glossary": [], "sections": [
                {"title": t, "level": 1, "start_block": b, "summary": "S", "importance": "core"}
                for t, b in zip(("1. Introduction", "2. Methods [[b3]]"), self.starts)]})
        else:
            answer = f"Clear answer {len(self.calls)}. [[b2]]"
        yield answer[:5]
        yield answer[5:]
        on_usage({"input": 100, "cached": 50, "output": 10, "cost": 0.01})


@pytest.fixture
def llm():
    return FakeLLM()


@pytest.fixture
def client(tmp_path, llm):
    return TestClient(create_app(Store(tmp_path), llm), base_url="http://localhost")


def make_pdf():
    def draw(page, n):
        page.insert_text((50, 100), ("1. Introduction", "2. Methods")[n], fontname="hebo", fontsize=12)
        page.insert_textbox((50, 130, 290, 400), LOREM, fontsize=10)
    return draw_pdf(draw, pages=2)


PDF = make_pdf()


def run(client, path, **kwargs):
    response = client.post(path, **kwargs)
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def upload(client):
    return client.post("/api/papers", files={"file": ("p.pdf", PDF, "application/pdf")}).json()["id"]


def test_read_a_paper_from_upload_to_question_and_reload(client, llm, tmp_path):
    pid = upload(client)
    assert run(client, f"/api/papers/{pid}/map")[-1]["type"] == "done"
    paper = client.get(f"/api/papers/{pid}").json()
    assert paper["title"] == "A Paper"
    assert [s["id"] for s in paper["map"]["sections"]] == ["s1", "s2"]

    events = run(client, f"/api/papers/{pid}/sections/s2/rewrite")
    assert "".join(e["text"] for e in events if e["type"] == "text") == events[-1]["result"]["text"]
    assert events[-1]["result"]["uncovered"] == ["b4"]  # the fake only cites b2

    run(client, f"/api/papers/{pid}/sections/s2/ask", json={"question": "Why?"})
    run(client, f"/api/papers/{pid}/sections/s2/ask", json={"question": "And then?"})
    assert [m["content"] for m in llm.calls[-1][1:]] == ["Why?", "Clear answer 3. [[b2]]", "And then?"]

    client.post(f"/api/papers/{pid}/progress", json={"current": "s2", "read": ["s1"]})

    # A new server on the same folder finds everything again, without new calls.
    calls = len(llm.calls)
    again = TestClient(create_app(Store(tmp_path), llm), base_url="http://localhost")
    paper = again.get(f"/api/papers/{pid}").json()
    assert (paper["current"], paper["read"], paper["rewritten"]) == ("s2", ["s1"], ["s2"])
    assert paper["usage"]["calls"] == 4 and paper["usage"]["cost"] == pytest.approx(0.04)
    saved = again.get(f"/api/papers/{pid}/sections/s2").json()
    assert len(saved["chat"]) == 2 and saved["rewrite"]["text"].startswith("Clear")
    assert again.get("/api/papers").json()["papers"][0]["read"] == 1
    assert upload(again) == pid and len(llm.calls) == calls


def test_model_errors_reach_the_page_and_can_be_retried(client, llm):
    pid = upload(client)
    llm.error = "OpenAI rejected the API key."
    assert run(client, f"/api/papers/{pid}/map")[-1] == {"type": "error", "message": llm.error}
    llm.error = None
    assert run(client, f"/api/papers/{pid}/map")[-1]["type"] == "done"


def test_a_map_may_write_its_start_blocks_like_citations(client, llm):
    llm.starts = ("[b1]", "[[b3]]")
    pid = upload(client)
    assert run(client, f"/api/papers/{pid}/map")[-1]["type"] == "done"
    sections = client.get(f"/api/papers/{pid}").json()["map"]["sections"]
    assert [(s["title"], s["blocks"][0]) for s in sections] == [("1. Introduction", "b1"), ("2. Methods", "b3")]


def test_a_copied_paper_folder_does_not_hide_the_papers(client, tmp_path):
    pid = upload(client)
    shutil.copytree(tmp_path / pid, tmp_path / f"{pid} copy")
    assert [p["id"] for p in client.get("/api/papers").json()["papers"]] == [pid]


def test_the_start_page_can_name_the_company_that_gets_the_paper(tmp_path):
    models = build_models(default_config(), tmp_path / "log")
    client = TestClient(create_app(Store(tmp_path), models), base_url="http://localhost")
    for name, maker in (("claude-opus-5-6", "Anthropic"), ("gpt-6-luna", "OpenAI"), ("gemini-helium", "Google")):
        models.switch(name)
        assert client.get("/api/papers").json()["maker"] == maker


def test_other_websites_and_bad_paths_are_refused(client):
    pid = upload(client)
    blocked = client.post(f"/api/papers/{pid}/map", headers={"Origin": "https://evil.example"})
    assert blocked.status_code == 403
    assert client.get("/api/papers", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/api/papers/0000000000000000").status_code == 404
    assert client.get("/api/papers/..%2f..").status_code == 404
    assert client.get(f"/api/papers/{pid}/pages/99.png").status_code == 404
    assert client.get(f"/api/papers/{pid}/pages/1.png").content[:4] == b"\x89PNG"


def test_a_saved_map_and_rewrite_are_not_paid_for_again(client, llm):
    pid = upload(client)
    run(client, f"/api/papers/{pid}/map")
    run(client, f"/api/papers/{pid}/map")
    assert len(llm.calls) == 1

    first = run(client, f"/api/papers/{pid}/sections/s1/rewrite")[-1]["result"]
    assert run(client, f"/api/papers/{pid}/sections/s1/rewrite") == [{"type": "done", "result": first}]
    assert len(llm.calls) == 2

    forced = run(client, f"/api/papers/{pid}/sections/s1/rewrite?again=true")[-1]["result"]
    assert len(llm.calls) == 3 and forced["text"] != first["text"]
    assert client.get(f"/api/papers/{pid}/sections/s1").json()["rewrite"] == forced


def test_a_bug_is_not_reported_as_not_found(tmp_path, llm):
    store = Store(tmp_path)
    client = TestClient(create_app(store, llm), base_url="http://localhost", raise_server_exceptions=False)
    pid = upload(client)
    store.state = lambda pid: {}  # a state file without the "usage" entry
    assert client.get(f"/api/papers/{pid}/usage").status_code == 500


class SlowLLM(FakeLLM):
    """A second model, whose calls wait for *gate*."""

    name, label, local = "slow", "Slow model", False

    def __init__(self):
        super().__init__()
        self.gate = threading.Event()

    def stream(self, pdf, blocks, messages, on_usage, schema=None):
        self.gate.wait(5)
        yield from super().stream(pdf, blocks, messages, on_usage)


def test_the_model_can_be_changed_from_the_page_and_is_remembered(tmp_path):
    fake, slow = FakeLLM(), SlowLLM()
    fake.name, fake.label, fake.local = "fake", "Fake model", False
    models = Models({"fake": fake, "slow": slow})
    store = Store(tmp_path)
    client = TestClient(create_app(store, models), base_url="http://localhost")
    pid = upload(client)
    run(client, f"/api/papers/{pid}/map")

    status = client.get("/api/models").json()
    assert (status["current"], status["state"]) == ("fake", "ready")
    assert [m["name"] for m in status["models"]] == ["fake", "slow"]
    assert client.post("/api/models/nope").status_code == 404

    assert client.post("/api/models/slow").json()["current"] == "slow"
    assert store.settings() == {"model": "slow"}
    assert client.get("/api/papers").json()["model"] == "Slow model"

    # While a call runs, the model cannot be changed.
    client.post(f"/api/papers/{pid}/sections/s1/prepare")
    refused = client.post("/api/models/fake")
    assert refused.status_code == 409 and "Wait until" in refused.json()["detail"]
    slow.gate.set()
    result = run(client, f"/api/papers/{pid}/sections/s1/rewrite")[-1]["result"]
    assert (result["model"], result["label"]) == ("slow", "Slow model")
    assert client.post("/api/models/fake").status_code == 200


def test_the_page_is_not_served_from_an_old_cache(client):
    for path in ("/", "/static/app.js"):
        assert client.get(path).headers["Cache-Control"] == "no-cache"
