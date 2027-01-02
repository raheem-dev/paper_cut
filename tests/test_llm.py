import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from types import SimpleNamespace

import anthropic
import httpx
import httpx2
import openai
import pytest
from google.genai import _interactions as gemini_errors

from paper_cut import llm, prompts
from paper_cut.config import AnthropicProfile, GeminiProfile, LlamaCppProfile, OpenAIProfile, Prices
from paper_cut.llm import LlmError, LocalLLM

BLOCKS = [{"id": "b1", "page": 1, "kind": "heading", "text": "1. Intro"}]
REQUEST = httpx.Request("POST", "http://127.0.0.1:8080/v1/chat/completions")


def test_cost_uses_the_price_of_each_kind_of_token():
    prices = Prices(input=2.00, cached=0.10, cache_write=2.50, output=10.00)
    # 100k plain at $2, 600k cached at $0.10, 300k cache writes at $2.50, 100k output at $10 per 1M.
    assert llm.usage_dict(1_000_000, 600_000, 300_000, 100_000, prices) == {
        "input": 1_000_000, "cached": 600_000, "output": 100_000, "cost": pytest.approx(2.01)}
    assert llm.usage_dict(1_000_000, 0, 0, 0, None)["cost"] is None
    # A long input makes the whole call dearer.
    long = prices.model_copy(update={"long_after": 100_000, "long_times": 5})
    assert llm.usage_dict(1_000_000, 600_000, 300_000, 100_000, long)["cost"] == pytest.approx(10.05)
    assert llm.usage_dict(100_000, 0, 0, 0, long)["cost"] == pytest.approx(0.2)


class FakeServer:
    url = "http://127.0.0.1:8080"
    log_path = Path("data/llama-server.log")

    def __init__(self, error=None):
        self.error = error

    def wait_ready(self, timeout):
        if self.error:
            raise LlmError(self.error)


def chunk(content=None, finish=None, usage=None, reasoning=None):
    delta = SimpleNamespace(content=content, reasoning_content=reasoning)
    return SimpleNamespace(usage=usage, choices=[] if usage else [SimpleNamespace(delta=delta, finish_reason=finish)])


class FakeClient:
    """Records the request and answers with *chunks*, or raises *error*."""

    def __init__(self, chunks=(), error=None):
        self.chunks, self.error, self.request = list(chunks), error, None
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.request = request
        if self.error:
            raise self.error
        return iter(self.chunks)


def local(client, server=None, **settings):
    profile = LlamaCppProfile(provider="llamacpp", hf="ggml-org/gpt-oss-20b-GGUF", context=8192, **settings)
    model = LocalLLM("gpt-oss", profile, server or FakeServer())
    model._client = client
    return model


def run(model):
    usages = []
    text = "".join(model.stream(b"%PDF", BLOCKS, [{"role": "user", "content": "Task"}], usages.append))
    return text, usages


def test_a_local_model_gets_the_blocks_and_answers_without_its_reasoning():
    usage = SimpleNamespace(prompt_tokens=900, completion_tokens=40,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=800))
    client = FakeClient([chunk(reasoning="Let me think."), chunk("Clear "), chunk("text."),
                         chunk(finish="stop"), chunk(usage=usage)])
    text, usages = run(local(client))
    assert text == "Clear text."
    assert usages == [{"input": 900, "cached": 800, "output": 40, "cost": 0.0}]
    # No PDF: instructions for text only, then the blocks, then the task.
    assert client.request["messages"] == [
        {"role": "system", "content": prompts.INSTRUCTIONS_TEXT},
        {"role": "user", "content": prompts.paper_text(BLOCKS)},
        {"role": "user", "content": "Task"}]
    # Settings that are not set are not sent.
    assert not {"temperature", "max_tokens", "extra_body"} & client.request.keys()


def test_a_local_model_sends_the_settings_of_its_profile():
    client = FakeClient([chunk("ok", finish="stop")])
    run(local(client, temperature=1.0, max_output_tokens=512, reasoning_effort="high"))
    assert client.request["temperature"] == 1.0 and client.request["max_tokens"] == 512
    assert client.request["extra_body"] == {"chat_template_kwargs": {"reasoning_effort": "high"}}


def test_local_model_failures_have_messages_for_the_reader():
    with pytest.raises(LlmError, match="cut off"):
        run(local(FakeClient([chunk("Half", finish="length")])))
    with pytest.raises(LlmError, match="Could not reach the local model"):
        run(local(FakeClient(error=openai.APIConnectionError(request=REQUEST))))
    too_long = openai.BadRequestError(
        "the request exceeds the available context size", body=None,
        response=httpx.Response(400, request=REQUEST))
    with pytest.raises(LlmError, match="does not fit in the model's context"):
        run(local(FakeClient(error=too_long)))
    with pytest.raises(LlmError, match="Try again"):
        run(local(FakeClient(error=openai.APIError("bad format", REQUEST, body=None))))
    with pytest.raises(LlmError, match="still loading"):
        run(local(FakeClient(), FakeServer(error="The local model is still loading.")))


def test_a_local_model_is_held_to_the_json_schema_of_the_answer():
    client = FakeClient([chunk("{}", finish="stop")])
    schema = {"type": "object"}
    list(local(client).stream(b"", BLOCKS, [], lambda usage: None, schema=schema))
    assert client.request["response_format"]["json_schema"]["schema"] == schema


def test_the_paper_does_not_go_through_a_proxy_to_a_local_model(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append((self.server.role, self.path))
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(500)
            self.end_headers()

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        server_bind = TCPServer.server_bind  # without looking up the computer's name, which can be slow

    servers = {role: Server(("127.0.0.1", 0), Handler) for role in ("model", "proxy")}
    urls = {}
    for role, server in servers.items():
        server.role = role
        urls[role] = f"http://127.0.0.1:{server.server_address[1]}"
        threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("http_proxy", urls["proxy"])
    fake = FakeServer()
    fake.url = urls["model"]
    try:
        with pytest.raises(LlmError):
            run(local(None, fake))
    finally:
        for server in servers.values():
            server.shutdown()
            server.server_close()
    assert seen == [("model", "/v1/chat/completions")]


def test_an_answer_that_just_ends_is_not_taken_as_complete():
    with pytest.raises(LlmError, match="before the answer was complete"):
        run(local(FakeClient([chunk("Half")])))
    half = Stream([SimpleNamespace(type="response.output_text.delta", delta="Half")])
    with pytest.raises(LlmError, match="before the answer was complete"):
        ask(paid("openai", half))
    done = SimpleNamespace(type="response.completed", response=SimpleNamespace(usage=None))
    assert ask(paid("openai", Stream([*half.parts, done])))[0] == "Half"


def test_an_openai_error_in_the_middle_of_an_answer_is_explained():
    with pytest.raises(LlmError, match="overloaded"):
        ask(paid("openai", Stream(error=openai.APIError("overloaded", REQUEST, body=None))))


HISTORY = [{"role": "user", "content": "Why?"}, {"role": "assistant", "content": "Because."},
           {"role": "user", "content": "And?"}]
PRICES = Prices(input=1.0, cached=0.1, cache_write=2.0, output=10.0)


def paid(provider, client):
    profile = {"anthropic": AnthropicProfile, "gemini": GeminiProfile, "openai": OpenAIProfile}[provider](
        provider=provider, model="m", label="Model M", prices=PRICES)
    model = llm.PAID_LLMS[provider]("m", profile)
    model._client = client
    return model


def ask(model, pdf=b"%PDF"):
    usages = []
    return "".join(model.stream(pdf, BLOCKS, HISTORY, usages.append, schema={"type": "object"})), usages


class Stream:
    """An open answer of a fake client, which records the request or raises *error*."""

    def __init__(self, parts=(), final=None, error=None):
        self.text_stream = self.parts = parts
        self.final, self.error, self.request = final, error, None
        self.messages = SimpleNamespace(stream=self.open)
        self.responses = self.messages
        self.interactions = SimpleNamespace(create=self.open)

    def open(self, **request):
        self.request = request
        if self.error:
            raise self.error
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass

    def __iter__(self):
        return iter(self.parts)

    def get_final_message(self):
        return self.final


def claude_answer(stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, usage=SimpleNamespace(
        input_tokens=1000, cache_read_input_tokens=100_000, cache_creation_input_tokens=10_000, output_tokens=500))


def test_claude_gets_the_pdf_and_the_blocks_as_a_cached_start():
    client = Stream(["Clear ", "text."], claude_answer())
    text, usages = ask(paid("anthropic", client))
    assert text == "Clear text."
    assert usages == [{"input": 111_000, "cached": 100_000, "output": 500, "cost": pytest.approx(0.036)}]
    first, *rest = client.request["messages"]
    assert [part["type"] for part in first["content"]] == ["document", "text"]
    assert first["content"][0]["source"]["data"] == "JVBERg==" and "cache_control" in first["content"][1]
    assert rest == HISTORY
    assert "schema" not in str(client.request) and "temperature" not in client.request


def http_error(sdk_error, status):
    request = httpx2.Request("POST", "https://api.example.com")
    return sdk_error("details", response=httpx2.Response(status, request=request), body=None)


@pytest.mark.parametrize(("client", "message"), [
    (Stream(["Half"], claude_answer("max_tokens")), "cut off"),
    (Stream([], claude_answer("refusal")), "Model M declined"),
    (Stream(error=http_error(anthropic.AuthenticationError, 401)), "Anthropic rejected the API key"),
    (Stream(error=http_error(anthropic.RateLimitError, 429)), "limit reached"),
    (Stream(error=http_error(anthropic.NotFoundError, 404)), "cannot use m"),
    (Stream(error=anthropic.APIConnectionError(request=httpx2.Request("POST", "https://a.example"))), "Could not reach"),
])
def test_claude_failures_have_messages_for_the_reader(client, message):
    with pytest.raises(LlmError, match=message):
        ask(paid("anthropic", client))


def test_a_pdf_too_large_for_claude_is_not_sent():
    client = Stream()
    with pytest.raises(LlmError, match="too large for Claude"):
        ask(paid("anthropic", client), b"0" * (24 * 1024**2))
    assert client.request is None


def event(kind, **fields):
    return SimpleNamespace(event_type=kind, **fields)


def delta(kind, text):
    return event("step.delta", delta=SimpleNamespace(type=kind, text=text))


def completed(status="completed"):
    return event("interaction.completed", interaction=SimpleNamespace(status=status, usage=SimpleNamespace(
        total_input_tokens=100_000, total_cached_tokens=90_000, total_output_tokens=400, total_thought_tokens=600)))


def test_gemini_gets_the_paper_and_the_conversation_and_does_not_store_them():
    client = Stream([event("interaction.created"), delta("thought_summary", "Hm."), delta("text", "Clear "),
                     delta("text", "text."), completed()])
    text, usages = ask(paid("gemini", client))
    assert text == "Clear text."
    # The thinking counts as output.
    assert usages == [{"input": 100_000, "cached": 90_000, "output": 1000, "cost": pytest.approx(0.029)}]
    request = client.request
    assert request["store"] is False and "generation_config" not in request
    assert [s["type"] for s in request["input"]] == ["user_input", "user_input", "model_output", "user_input"]
    assert [part["type"] for part in request["input"][0]["content"]] == ["document", "text"]


def test_the_gemini_library_accepts_the_request(monkeypatch):
    """The real library, with a fake connection: it checks the request and reads the events."""
    sent = []

    def answer(request):
        sent.append(json.loads(request.content))
        events = [{"event_type": "step.delta", "index": 0, "delta": {"type": "text", "text": "Hello"}},
                  {"event_type": "interaction.completed", "interaction": {
                      "id": "i", "status": "completed", "usage": {"total_input_tokens": 10, "total_output_tokens": 2}}}]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                               text="".join(f"data: {json.dumps(e)}\n\n" for e in events))
    from google import genai
    from google.genai import types
    client = genai.Client(api_key="k", http_options=types.HttpOptions(
        httpx_client=httpx2.Client(transport=httpx2.MockTransport(answer))))
    text, usages = ask(paid("gemini", client))
    assert text == "Hello" and usages[0]["input"] == 10
    assert sent[0]["store"] is False and sent[0]["input"][2]["content"][0]["text"] == "Because."


@pytest.mark.parametrize(("client", "message"), [
    (Stream([delta("text", "Half"), completed("incomplete")]), "cut off"),
    (Stream([delta("text", "Half")]), "connection to Google was lost"),
    (Stream([event("error", error=SimpleNamespace(message="overloaded"))]), "overloaded"),
    (Stream(error=http_error(gemini_errors.RateLimitError, 429)), "limit reached"),
    (Stream(error=gemini_errors.BadRequestError("API_KEY_INVALID", body=None, response=httpx2.Response(
        400, request=httpx2.Request("POST", "https://g.example")))), "Google rejected the API key"),
])
def test_gemini_failures_have_messages_for_the_reader(client, message):
    with pytest.raises(LlmError, match=message):
        ask(paid("gemini", client))
