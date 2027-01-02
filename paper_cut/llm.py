"""The model calls: Claude, OpenAI, Gemini, or a local model served by llama-server. Nothing else
in the app knows which provider is used.

Every call starts with the same content (instructions, the paper, numbered blocks) and puts
the task last. The companies cache that shared start (OpenAI for 30 minutes, Claude for an hour),
so later calls about the same paper cost far less, and llama-server reuses it too, so it reads the paper only once. Anything
that changes the start loses the saving.
"""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Literal

import openai
from pydantic import BaseModel

from . import prompts
from .config import LlamaCppProfile, Prices, label


class Section(BaseModel):
    """One section as the model reports it.

    sections.build_sections turns start_block into a range of blocks.
    """
    title: str
    level: Literal[1, 2, 3]
    start_block: str
    summary: str
    importance: Literal["core", "supporting", "skim"]


class Term(BaseModel):
    """One glossary entry."""

    term: str
    meaning: str


class PaperMap(BaseModel):
    """The map the model returns for a paper. Its JSON schema is added to the map prompt."""

    title: str
    problem: str
    claim: str
    sections: list[Section]
    glossary: list[Term]


class LlmError(RuntimeError):
    """A failed call; the message is meant for the user."""


@dataclass(frozen=True)
class Company:
    """A company whose models need an API key."""

    name: str  # as the page shows it
    maker: str  # whose key it is
    env: str  # the environment variable with the key
    key_page: str  # where to get a key


COMPANIES = {
    "anthropic": Company("Claude", "Anthropic", "ANTHROPIC_API_KEY", "https://platform.claude.com/settings/keys"),
    "openai": Company("OpenAI", "OpenAI", "OPENAI_API_KEY", "https://platform.openai.com/api-keys"),
    "gemini": Company("Gemini", "Google", "GEMINI_API_KEY", "https://aistudio.google.com/api-keys"),
}

_entered_keys: dict[str, str] = {}  # the keys typed into the page since the app started, by provider


def store_key(provider: str, key: str) -> bool:
    """Use *key* from now on, and save it in the keyring. Returns False if that fails."""
    _entered_keys[provider] = key
    try:
        import keyring

        keyring.set_password("keys", f"{provider}_api_key", key)
        return keyring.get_password("keys", f"{provider}_api_key") == key
    except Exception:
        return False


def resolve_key(provider: str) -> str | None:
    """The key typed into the page, the environment variable, or the keyring entry keys/<provider>_api_key."""
    if key := _entered_keys.get(provider) or os.environ.get(COMPANIES[provider].env):
        return key
    if _in_secret_service(provider) is False:  # reading would ask for the keyring's password for nothing
        return None
    try:
        import keyring

        return keyring.get_password("keys", f"{provider}_api_key")
    except Exception:
        return None


def key_exists(provider: str) -> bool:
    """True if resolve_key should find a key. A saved key is not read: the Mac or Linux may ask for a password then."""
    if _entered_keys.get(provider) or os.environ.get(COMPANIES[provider].env):
        return True
    if _in_mac_keychain(provider):
        return True
    if (found := _in_secret_service(provider)) is not None:
        return found
    return bool(resolve_key(provider))


def _in_mac_keychain(provider: str) -> bool:
    """True if this is a Mac whose keychain has an entry for the company's key. Looks only at its name."""
    if sys.platform != "darwin":
        return False
    try:
        # Without -w or -g, this command leaves the password alone.
        found = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", "keys", "-a", f"{provider}_api_key"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return found.returncode == 0


def _in_secret_service(provider: str) -> bool | None:
    """On Linux, whether the keyring has an entry for the company's key; None if it cannot tell.

    Looks only at the entries' names, which a locked keyring shows. keyring itself unlocks the
    keyring before it looks, which asks for its password even when there is no key.
    """
    if sys.platform != "linux":
        return None
    try:
        from contextlib import closing

        import keyring
        import secretstorage
        from keyring.backends import SecretService

        if not isinstance(keyring.get_keyring(), SecretService.Keyring):
            return None
        with closing(secretstorage.dbus_init()) as connection:
            items = secretstorage.search_items(connection, {"service": "keys", "username": f"{provider}_api_key"})
            return next(items, None) is not None
    except Exception:
        return None


def usage_dict(total: int, cached: int, written: int, output: int, prices: Prices | None) -> dict:
    """Token counts of one paid call, and its cost if the model's prices are known.

    *total* counts all input tokens, with those read from the cache (*cached*) and those saved
    in it (*written*). Returns input, cached, output and cost. The cost is in USD and is an
    estimate from the list prices in the config. It is None for a model without prices.
    """
    cost = None
    if prices:
        cache_write = prices.input if prices.cache_write is None else prices.cache_write
        cost = ((total - cached - written) * prices.input + cached * prices.cached + written * cache_write
                + output * prices.output) / 1e6
        if prices.long_after and total > prices.long_after:
            cost *= prices.long_times
    return {"input": total, "cached": cached, "output": output, "cost": cost}


class PaidLLM:
    """A model of a company's API. The subclasses make the calls.

    The connection is made on first use, so the app starts without a key. name is the model's
    name in the config, label its menu text and model the API model.
    """

    local = False
    provider: str

    def __init__(self, name: str, profile) -> None:
        self.name, self.profile = name, profile
        self.label, self.model = label(name, profile), profile.model
        self._client = None

    @property
    def company(self) -> Company:
        return COMPANIES[self.provider]

    def _connect(self, key: str):
        """The company's client for *key*."""
        raise NotImplementedError

    def _get_client(self):
        """The client, created on first use. Raises LlmError if no key is found."""
        if self._client is None:
            key = resolve_key(self.provider)
            if not key:
                raise LlmError(f"No {self.company.maker} key found. Press Models at the top of the page and enter it.")
            self._client = self._connect(key)
        return self._client

    def forget_key(self) -> None:
        """Look the key up again at the next call, after it was changed."""
        self._client = None

    def _status_error(self, status: int | None, message: str) -> LlmError:
        """What to tell the user about an error answer of the API."""
        maker = self.company.maker
        if status == 401:
            return LlmError(f"{maker} rejected the API key. Press Models at the top of the page to enter another.")
        if status in (402, 429):
            return LlmError(f"{maker} rate limit or spending limit reached. Wait a little, or check "
                            "your account's billing.")
        if status == 404:
            return LlmError(f"Your {maker} account cannot use {self.model}. Choose another model.")
        return LlmError(f"{maker} returned an error ({status}): {message}")


class OpenAILLM(PaidLLM):
    """A model of the OpenAI API."""

    provider = "openai"

    def _connect(self, key: str) -> openai.OpenAI:
        return openai.OpenAI(api_key=key, timeout=self.profile.timeout or 600)

    def stream(self, pdf: bytes, blocks: list[dict], messages: list[dict],
               on_usage: Callable[[dict], None], schema: dict | None = None) -> Iterator[str]:
        """Send the paper and *messages* to the model. Yields the answer as text pieces. Paid.

        *pdf* is the file's content and *blocks* its blocks as dicts. *messages* holds the task
        and any earlier turns, as role and content dicts. *on_usage* is called once with the
        call's token counts (see usage_dict) when the call ends or is cut off. *schema* is the
        JSON schema of the answer, if it is JSON; it is not sent, see below.

        Raises LlmError, with a message meant for the user, on any failure. Nothing is sent
        until the first piece is requested.
        """
        paper = {"role": "user", "content": [
            {"type": "input_file", "filename": "paper.pdf",
             "file_data": "data:application/pdf;base64," + base64.b64encode(pdf).decode()},
            # Everything up to here is the same in every call, so it is cached. Do not use
            # text_format for JSON: a schema changes the prefix, and the paper is paid for twice.
            {"type": "input_text", "text": prompts.paper_text(blocks),
             "prompt_cache_breakpoint": {"mode": "explicit"}},
        ]}
        options = {}
        if self.profile.temperature is not None:
            options["temperature"] = self.profile.temperature
        if self.profile.max_output_tokens is not None:
            options["max_output_tokens"] = self.profile.max_output_tokens
        completed = False
        try:
            with self._get_client().responses.stream(
                model=self.model,
                instructions=prompts.INSTRUCTIONS,
                input=[paper, *messages],
                prompt_cache_options={"mode": "explicit"},
                store=False,
                **options,
            ) as stream:
                for event in stream:
                    if event.type == "response.output_text.delta":
                        yield event.delta
                    elif event.type == "response.refusal.done":
                        raise LlmError(f"The model declined: {event.refusal}")
                    elif event.type in ("response.completed", "response.incomplete"):
                        completed = True
                        if event.response.usage:
                            usage = event.response.usage
                            details = usage.input_tokens_details
                            on_usage(usage_dict(usage.input_tokens, details.cached_tokens or 0,
                                                getattr(details, "cache_write_tokens", 0) or 0,
                                                usage.output_tokens, self.profile.prices))
                        if event.type == "response.incomplete":
                            reason = getattr(event.response.incomplete_details, "reason", "unknown")
                            raise LlmError(f"The answer was cut off ({reason}). Try again.")
                    elif event.type == "response.failed":
                        detail = getattr(event.response.error, "message", "no details given")
                        raise LlmError(f"OpenAI could not finish the request: {detail}")
                    elif event.type == "error":
                        raise LlmError(f"OpenAI reported an error: {event.message}")
        except openai.APIConnectionError as exc:
            raise LlmError("Could not reach OpenAI. Check the network connection.") from exc
        except openai.APIStatusError as exc:
            raise self._status_error(exc.status_code, exc.message) from exc
        except openai.APIError as exc:  # sent in the middle of the answer
            raise LlmError(f"OpenAI reported an error: {exc.message}") from exc
        if not completed:
            raise LlmError("The connection to OpenAI was lost before the answer was complete. Try again.")


class ClaudeLLM(PaidLLM):
    """A Claude model of the Anthropic API."""

    provider = "anthropic"
    MAX_PDF = 23 * 1024**2  # a request may hold 32 MB, and base64 adds a third

    def _connect(self, key: str):
        import anthropic  # here, because it takes a while to load and most people need one company

        return anthropic.Anthropic(api_key=key, timeout=self.profile.timeout or 600)

    def stream(self, pdf: bytes, blocks: list[dict], messages: list[dict],
               on_usage: Callable[[dict], None], schema: dict | None = None) -> Iterator[str]:
        """Like OpenAILLM.stream. *schema* is not sent, for the same reason."""
        import anthropic

        if len(pdf) > self.MAX_PDF:
            raise LlmError("This PDF is too large for Claude, which takes up to 23 MB. Choose another model.")
        paper = {"role": "user", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                            "data": base64.b64encode(pdf).decode()}},
            # The start up to here is cached for an hour: reading a section can take longer than
            # the usual 5 minutes.
            {"type": "text", "text": prompts.paper_text(blocks),
             "cache_control": {"type": "ephemeral", "ttl": "1h"}},
        ]}
        try:
            with self._get_client().messages.stream(
                model=self.model,
                max_tokens=self.profile.max_output_tokens or 64000,
                system=prompts.INSTRUCTIONS,
                messages=[paper, *messages],
                output_config={"effort": "medium"},
            ) as stream:
                yield from stream.text_stream
                answer = stream.get_final_message()
        except anthropic.APIConnectionError as exc:
            raise LlmError("Could not reach Anthropic. Check the network connection.") from exc
        except anthropic.APIStatusError as exc:
            raise self._status_error(exc.status_code, exc.message) from exc
        usage = answer.usage
        cached, written = usage.cache_read_input_tokens or 0, usage.cache_creation_input_tokens or 0
        on_usage(usage_dict(usage.input_tokens + cached + written, cached, written, usage.output_tokens,
                            self.profile.prices))
        if answer.stop_reason == "refusal":
            raise LlmError(f"{self.label} declined to answer. Choose another model.")
        if answer.stop_reason != "end_turn":
            raise LlmError(f"The answer was cut off ({answer.stop_reason}). Try again.")


class GeminiLLM(PaidLLM):
    """A model of Google's Gemini API."""

    provider = "gemini"

    def _connect(self, key: str):
        from google import genai  # here, because it takes a while to load
        from google.genai import types

        return genai.Client(api_key=key, http_options=types.HttpOptions(
            timeout=int(1000 * (self.profile.timeout or 600))))

    def stream(self, pdf: bytes, blocks: list[dict], messages: list[dict],
               on_usage: Callable[[dict], None], schema: dict | None = None) -> Iterator[str]:
        """Like OpenAILLM.stream. *schema* is not sent, for the same reason.

        Google caches the shared start by itself, without a promise to keep it.
        """
        from google.genai import _interactions as errors  # where the SDK has this API's errors

        steps = [{"type": "user_input", "content": [
            {"type": "document", "mime_type": "application/pdf", "data": base64.b64encode(pdf).decode()},
            {"type": "text", "text": prompts.paper_text(blocks)}]}]
        steps += [{"type": "model_output" if m["role"] == "assistant" else "user_input",
                   "content": [{"type": "text", "text": m["content"]}]} for m in messages]
        settings = {"max_output_tokens": self.profile.max_output_tokens, "temperature": self.profile.temperature}
        settings = {k: v for k, v in settings.items() if v is not None}
        done = None
        try:
            with self._get_client().interactions.create(
                model=self.model, system_instruction=prompts.INSTRUCTIONS, input=steps, stream=True,
                store=False,  # do not keep the paper at Google for later calls
                automatic_continuation=False,  # it would send, and bill, the paper again
                **({"generation_config": settings} if settings else {}),
            ) as stream:
                for event in stream:
                    if event.event_type == "step.delta" and event.delta.type == "text":
                        yield event.delta.text
                    elif event.event_type == "error":
                        raise LlmError(f"Google reported an error: {getattr(event.error, 'message', 'no details given')}")
                    elif event.event_type == "interaction.completed":
                        done = event.interaction
        except errors.APIConnectionError as exc:
            raise LlmError("Could not reach Google. Check the network connection.") from exc
        except errors.APIError as exc:
            # A wrong key is answered with 400 instead of 401.
            wrong_key = "API_KEY_INVALID" in f"{exc.body} {exc}"
            raise self._status_error(401 if wrong_key else exc.status_code, exc.message) from exc
        if done is None:
            raise LlmError("The connection to Google was lost before the answer was complete. Try again.")
        if usage := done.usage:
            on_usage(usage_dict(usage.total_input_tokens or 0, usage.total_cached_tokens or 0, 0,
                                # Google counts the thinking apart, and bills it as output.
                                (usage.total_output_tokens or 0) + (usage.total_thought_tokens or 0),
                                self.profile.prices))
        if done.status != "completed":
            raise LlmError(f"The answer was cut off ({done.status}). Try again.")


PAID_LLMS = {llm.provider: llm for llm in (ClaudeLLM, OpenAILLM, GeminiLLM)}


class LocalLLM:
    """A model on this computer, served by llama-server (see local_server.py).

    It gets the numbered blocks but not the PDF, because llama-server does not read PDFs.
    Calls cost nothing. *server* is the LlamaServer that runs the model.
    """

    local = True

    def __init__(self, name: str, profile: LlamaCppProfile, server) -> None:
        self.name, self.profile, self.server = name, profile, server
        self.label, self.model = label(name, profile), profile.hf or profile.file
        self._client: openai.OpenAI | None = None
        self._url = server.url

    def _get_client(self) -> openai.OpenAI:
        if self._client is None or self._url != self.server.url:  # the port can change on a restart
            self._url = self.server.url
            # trust_env=False: a company's proxy must not get the paper, and cannot reach this computer.
            self._client = openai.OpenAI(base_url=f"{self.server.url}/v1", api_key="local",
                                         timeout=self.profile.timeout or 1800, max_retries=0,
                                         http_client=openai.DefaultHttpxClient(trust_env=False))
        return self._client

    def stream(self, pdf: bytes, blocks: list[dict], messages: list[dict],
               on_usage: Callable[[dict], None], schema: dict | None = None) -> Iterator[str]:
        """Like OpenAILLM.stream. *pdf* is not used, and the answer is held to *schema*.

        Waits for the model to finish loading first. Only the answer is yielded: the
        reasoning of a thinking model such as gpt-oss is left out.
        """
        self.server.wait_ready(self.profile.timeout or 1800)
        options = {}
        if self.profile.temperature is not None:
            options["temperature"] = self.profile.temperature
        if self.profile.max_output_tokens is not None:
            options["max_tokens"] = self.profile.max_output_tokens
        if self.profile.reasoning_effort is not None:
            options["extra_body"] = {"chat_template_kwargs": {"reasoning_effort": self.profile.reasoning_effort}}
        if schema is not None:
            options["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
        finish = usage = None
        try:
            stream = self._get_client().chat.completions.create(
                model=self.name,
                # The same start in every call, so llama-server reuses what it read before.
                messages=[{"role": "system", "content": prompts.INSTRUCTIONS_TEXT},
                          {"role": "user", "content": prompts.paper_text(blocks)}, *messages],
                stream=True,
                stream_options={"include_usage": True},
                **options,
            )
            for chunk in stream:
                if chunk.usage:
                    usage = chunk.usage
                for choice in chunk.choices:
                    if choice.delta is not None and choice.delta.content:
                        yield choice.delta.content
                    if choice.finish_reason:
                        finish = choice.finish_reason
        except openai.APITimeoutError as exc:
            raise LlmError("The local model took too long to answer. Try again, or raise timeout in "
                           "config.json.") from exc
        except openai.APIConnectionError as exc:
            raise LlmError(f"Could not reach the local model at {self.server.url}. It may have "
                           f"stopped; see {self.server.log_path}.") from exc
        except openai.APIStatusError as exc:
            if exc.status_code == 400 and "context" in str(exc.message).lower():
                raise LlmError("The paper does not fit in the model's context. Raise context for this "
                               "model in config.json, or use a model with more memory to spare.") from exc
            raise LlmError(f"The local model returned an error ({exc.status_code}): {exc.message}") from exc
        except openai.APIError as exc:  # sent in the middle of the answer
            raise LlmError(f"The local model wrote an answer that cannot be used. Try again. ({exc.message})") from exc
        finally:
            if usage is not None:
                details = getattr(usage, "prompt_tokens_details", None)
                on_usage({"input": usage.prompt_tokens, "cached": getattr(details, "cached_tokens", 0) or 0,
                          "output": usage.completion_tokens, "cost": 0.0})
        if finish == "length":
            raise LlmError("The answer was cut off (length). Try again, or raise max_output_tokens or "
                           "context in config.json.")
        if finish is None:
            raise LlmError("The local model stopped before the answer was complete. Try again.")
