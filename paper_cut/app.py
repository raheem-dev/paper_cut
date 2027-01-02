"""The local web server. It connects the browser page, the store and the model.

One paper goes through these steps: upload (pdf.py makes the blocks), map (one model call),
then one rewrite per section, and questions about each section. Model calls run as
background jobs (jobs.py). Their text is streamed to the page as one JSON object per line.
The model can be changed from the page (models.py).

Start the server with "uv run paper-cut"; see main().
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import leaderboard, prompts, setup
from .config import DEFAULT_PATH, HOME, PAID, ConfigError, load_config, paid_profiles
from .hardware import Computer, this_computer
from .jobs import Job, Jobs
from .llm import LlmError, PaperMap
from .local_server import free_port, open_local, port_in_use
from .models import Models, build_models, startup_choice
from .pdf import PdfError, extract_blocks, render_page
from .sections import build_sections, check_rewrite, without_citations
from .store import NotFound, Store

STATIC = Path(__file__).parent / "static"
MAX_PDF_MB = 35  # OpenAI allows 50 MB per request, and base64 adds a third

CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")


class Question(BaseModel):
    """Body of an ask request."""

    question: str = Field(min_length=1, max_length=8000)


class Key(BaseModel):
    """Body of a request that saves a company's key. model is the one the user wants to use.

    It has no limits to check, because a refused request would send the key back.
    """

    key: str
    model: str = ""


class Progress(BaseModel):
    """Body of a progress request. A field that is left out is not changed."""

    current: str | None = None
    read: list[str] | None = None


def create_app(store: Store, models, computer: Computer | None = None, quit=None) -> FastAPI:
    """Build the web app.

    *computer* is measured if it is not given. *quit* is called to stop the app from the page.

    *models* is a models.Models, or one model with a stream method like OpenAILLM.stream (the
    tests pass a fake one). An unknown paper, section, page or model raises NotFound, which
    is answered with 404. Local models are stopped when the app stops.
    """
    if not isinstance(models, Models):
        models = Models.single(models)

    @asynccontextmanager
    async def lifespan(app):
        yield
        models.close()

    app = FastAPI(title="paper_cut", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    jobs = Jobs()
    found: dict[str, dict] = {}  # models from the leaderboard that can be chosen, by name

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        """Refuse requests sent by other websites, and add the security headers.

        Without this, any website open in the browser could start paid calls here.
        """
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
        response = await call_next(request)
        # The page and its files are revalidated on every load, so a new version shows at once.
        if not request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(NotFound)
    async def not_found(request: Request, exc: NotFound):
        """Answer 404 for an unknown ID."""
        return JSONResponse({"detail": "Not found."}, status_code=404)

    def stream(job: Job) -> StreamingResponse:
        """Stream a job's events to the browser, one JSON object per line."""
        return StreamingResponse(job.events(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store"})

    def finished(result: dict) -> StreamingResponse:
        """A stream that ends at once with *result*, for work that is already saved."""
        line = json.dumps({"type": "done", "result": result}) + "\n"
        return StreamingResponse(iter([line]), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store"})

    def find_section(pid: str, sid: str) -> dict:
        """The readable section *sid* of paper *pid*. Raises NotFound if there is none.

        Every route that takes a section ID calls this first. That is what makes the ID safe to
        use in a file name (see store.Store).
        """
        for s in (store.map(pid) or {}).get("sections", []):
            if s["id"] == sid and s["readable"]:
                return s
        raise NotFound(sid)

    def call(llm, pid: str, messages: list[dict], **options):
        """A model call about paper *pid*, as a stream of text pieces. Paid for a company's model.

        *llm* is the model, models.current when the job started. The call's token use is
        added to the paper's total. Nothing is sent until the stream is read.
        """
        return llm.stream(store.pdf_path(pid).read_bytes(), store.blocks(pid)["blocks"], messages,
                          lambda usage: store.add_usage(pid, usage), **options)

    def map_job(pid: str) -> Job:
        """Start the job that maps paper *pid*, or join it if it is running. Paid.

        On success the job saves the map and sets the paper's title. It does not check for a
        saved map; make_map does. A second map would change the section IDs that saved
        rewrites and questions are filed under.
        """
        llm = models.current

        def work():
            text = ""
            schema = PaperMap.model_json_schema()
            task = prompts.MAP_TASK + json.dumps(schema)
            for part in call(llm, pid, [{"role": "user", "content": task}], schema=schema):
                text += part
                yield part
            try:
                answer = PaperMap.model_validate_json(text[text.find("{"):text.rfind("}") + 1]).model_dump()
            except ValidationError as exc:
                raise LlmError("The model returned an unusable map. Try again.") from exc
            raw = without_citations(answer)
            # Some models write a start block like a citation, "[b1]", so it is taken from the answer.
            sections = [{**s, "start_block": a["start_block"]} for s, a in zip(raw["sections"], answer["sections"])]
            raw["sections"] = build_sections(sections, store.blocks(pid)["blocks"])
            if not any(s["readable"] for s in raw["sections"]):
                raise LlmError("The model found no sections in this paper. Try again.")
            store.save_map(pid, raw)
            store.update_state(pid, title=raw["title"] or store.state(pid)["filename"])
            return {}
        return jobs.start((pid, "map"), work)

    def rewrite_job(pid: str, sid: str) -> Job:
        """Start the job that rewrites one section, or join it if it is running. Paid.

        The job's result is the saved rewrite: text, model (its name in the config), label
        (its menu text), uncovered and unknown (see sections.check_rewrite). It does not
        check for a saved rewrite; the routes do.
        """
        section = find_section(pid, sid)
        llm = models.current

        def work():
            task = prompts.REWRITE_TASK.format(
                title=section["title"], first=section["blocks"][0], last=section["blocks"][-1])
            text = ""
            for part in call(llm, pid, [{"role": "user", "content": task}]):
                text += part
                yield part
            if not text.strip():
                raise LlmError("The model returned an empty rewrite. Try again.")
            result = {"text": text, "model": llm.name, "label": llm.label,
                      **check_rewrite(text, section, store.blocks(pid)["blocks"])}
            store.save_rewrite(pid, sid, result)
            return result
        return jobs.start((pid, "rewrite", sid), work)

    @app.get("/")
    def index():
        """The page itself."""
        return FileResponse(STATIC / "index.html")

    @app.get("/api/papers")
    def list_papers():
        """All papers, most recently opened first, and the model in use (its label, whether it
        runs on this computer, and the company that gets the papers if it does not)."""
        llm = models.current
        company = getattr(llm, "company", None)
        return {"papers": store.papers(), "model": llm.label, "local": llm.local,
                "maker": company.maker if company else None}

    @app.get("/api/models")
    def get_models():
        """The models of the config, the current one and its state (see Models.status)."""
        return models.status()

    @app.post("/api/models/{name}")
    def choose_model(name: str):
        """Switch to model *name* and remember the choice. Answers with the new status.

        Answers 409 while a model call runs, so no rewrite or answer is cut off.
        """
        if name not in models.llms and name not in found:
            raise NotFound(name)
        if jobs.any_running():
            raise HTTPException(409, "Wait until the current rewrite or answer has finished, then "
                                     "change the model.")
        if name not in models.llms:
            models.add(name, leaderboard.profile(found[name]))
        models.switch(name)
        store.save_settings(model=name)
        return models.status()

    @app.get("/api/setup")
    def get_setup():
        """What the welcome page shows (see setup.describe)."""
        return {**setup.describe(models, computer or this_computer(HOME)), "can_quit": quit is not None}

    @app.get("/api/setup/free")
    def get_free_models():
        """The free models that this computer can run (see leaderboard.describe). Slow once a day."""
        here = computer or this_computer(HOME)
        try:
            fits = leaderboard.find(here)
        except ValueError as exc:
            raise HTTPException(502, f"The list of free models is not available: {exc}.") from exc
        named = models.llms.keys() - models.extra
        found.update({m["name"]: m for m in fits if m["name"] not in named})
        return {"models": leaderboard.describe([m for m in fits if m["name"] in found], here)}

    @app.post("/api/setup/cancel")
    def cancel_download():
        """Stop downloading a model. It continues where it left off when it is chosen again."""
        models.cancel()
        if not models.chosen:
            store.save_settings(model=None)
        return models.status()

    @app.post("/api/keys/{provider}")
    def save_api_key(provider: str, body: Key):
        """Check and save a company's API key. It is never sent back or written to a log.

        Answers with saved: false if it is kept only until the app closes.
        """
        if provider not in PAID:
            raise NotFound(provider)
        names = [m.name for m in models.llms.values() if not m.local and m.provider == provider]
        if not names:
            raise HTTPException(409, "The config has no model of this company.")
        model = models.llms[body.model if body.model in names else names[0]].model
        try:
            saved = setup.save_key(provider, body.key, model)
        except LlmError as exc:
            raise HTTPException(422, str(exc)) from exc
        models.forget_key(provider)
        return {"saved": saved}

    @app.post("/api/quit", status_code=202)
    def quit_app():
        """Stop the app and llama-server."""
        if quit is None:
            raise NotFound("quit")
        quit()
        return {}

    @app.post("/api/papers")
    def upload(file: UploadFile):
        """Add a PDF and return its ID. The same file always gets the same ID.

        Answers 413 if the file is too large, and 422 if it cannot be used (see pdf.PdfError).
        Makes no model call.
        """
        data = file.file.read(MAX_PDF_MB * 1024 * 1024 + 1)
        if len(data) > MAX_PDF_MB * 1024 * 1024:
            raise HTTPException(413, f"The PDF is larger than {MAX_PDF_MB} MB.")
        try:
            return {"id": store.add(data, file.filename or "paper.pdf", extract_blocks)}
        except PdfError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/papers/{pid}")
    def get_paper(pid: str):
        """Everything the page needs to open a paper.

        That is its state, blocks, page sizes, map (null until mapped) and the IDs of the
        sections that have a saved rewrite.
        """
        content = store.blocks(pid)
        return {"id": pid, **store.state(pid), **content, "map": store.map(pid),
                "rewritten": store.rewritten(pid)}

    @app.get("/api/papers/{pid}/usage")
    def get_usage(pid: str):
        """Token counts and estimated cost of the paper so far."""
        return store.state(pid)["usage"]

    @app.get("/api/papers/{pid}/pages/{page}.png")
    def get_page(pid: str, page: int):
        """One page of the original as a PNG image. Pages count from 1."""
        if not 1 <= page <= len(store.blocks(pid)["pages"]):
            raise NotFound(page)
        return Response(render_page(str(store.pdf_path(pid)), page), media_type="image/png",
                        headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/papers/{pid}/map")
    def make_map(pid: str):
        """Map the paper and stream the progress. Paid, but only the first time.

        A paper is mapped once. If the map is saved already, this ends at once without a
        model call.
        """
        store.dir(pid)
        if job := jobs.running_job((pid, "map")):
            return stream(job)
        if store.map(pid) is not None:
            return finished({})
        return stream(map_job(pid))

    @app.get("/api/papers/{pid}/sections/{sid}")
    def get_section(pid: str, sid: str):
        """The saved rewrite (or null) and the questions asked so far. No model call."""
        find_section(pid, sid)
        return {"rewrite": store.rewrite(pid, sid), "chat": store.chat(pid, sid)}

    @app.post("/api/papers/{pid}/sections/{sid}/rewrite")
    def make_rewrite(pid: str, sid: str, again: bool = False):
        """Stream the section's rewrite. Paid only if a new rewrite is written.

        A rewrite that is being written is joined. Otherwise a saved rewrite is returned at
        once, unless *again* asks for a new one. So a retry never pays twice.
        """
        find_section(pid, sid)
        # Look for a running job first: it saves its rewrite before it counts as finished.
        if job := jobs.running_job((pid, "rewrite", sid)):
            return stream(job)
        saved = store.rewrite(pid, sid)
        if saved is not None and not again:
            return finished(saved)
        return stream(rewrite_job(pid, sid))

    @app.post("/api/papers/{pid}/sections/{sid}/prepare", status_code=202)
    def prepare(pid: str, sid: str):
        """Start a rewrite without waiting, so the next section opens at once.

        Paid, unless the rewrite is already saved or being written.
        """
        find_section(pid, sid)
        if store.rewrite(pid, sid) is None:
            rewrite_job(pid, sid)
        return {}

    @app.post("/api/papers/{pid}/sections/{sid}/ask")
    def ask(pid: str, sid: str, body: Question):
        """Answer a question about the section and stream the answer. Paid.

        The model gets the section's rewrite and the earlier questions of this section. The
        question and its answer are saved once the answer is complete. Answers 409 if the
        section has no rewrite yet, or if a question is still being answered.
        """
        section = find_section(pid, sid)
        rewrite = store.rewrite(pid, sid)
        if rewrite is None:
            raise HTTPException(409, "Wait until the section has been rewritten.")

        llm = models.current

        def work():
            messages = [{"role": "user", "content": prompts.ASK_CONTEXT.format(
                title=section["title"], first=section["blocks"][0], last=section["blocks"][-1],
                rewrite=rewrite["text"])}]
            for turn in store.chat(pid, sid):
                messages += [{"role": "user", "content": turn["question"]},
                             {"role": "assistant", "content": turn["answer"]}]
            messages.append({"role": "user", "content": body.question})
            answer = ""
            for part in call(llm, pid, messages):
                answer += part
                yield part
            if not answer.strip():
                raise LlmError("The model returned an empty answer. Try again.")
            store.add_chat(pid, sid, body.question, answer)
            return {}
        job = jobs.start((pid, "ask", sid), work, join=False)
        if job is None:
            raise HTTPException(409, "The previous question is still being answered.")
        return stream(job)

    @app.post("/api/papers/{pid}/progress")
    def save_progress(pid: str, body: Progress):
        """Save the reading progress, and mark the paper as just opened."""
        store.update_state(pid, opened=time.time(), **body.model_dump(exclude_none=True))
        return {}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def already_running(port: int) -> bool:
    """True if paper_cut answers on *port*."""
    try:
        with open_local(f"http://127.0.0.1:{port}/api/models") as response:
            return "current" in json.load(response)
    except (OSError, ValueError):
        return False


def open_when_ready(port: int) -> None:
    """Open the page in the browser as soon as the app answers."""
    for _ in range(150):
        if already_running(port):
            webbrowser.open(f"http://127.0.0.1:{port}")
            return
        time.sleep(0.2)


def main() -> None:
    """Command-line entry point: read the options and the config, and serve on this computer only.

    A command-line option wins over an environment variable, which wins over the config file.
    """
    import truststore
    import uvicorn

    parser = argparse.ArgumentParser(description="Read papers section by section.")
    parser.add_argument("--port", type=int, help="the port of the page (default: app.port, 8321)")
    parser.add_argument("--data", type=Path, help="where papers are saved (default: app.data, data/)")
    parser.add_argument("--config", type=Path, help=f"the config file (default: {DEFAULT_PATH})")
    parser.add_argument("--use", help="the model to start with, by its name in the config")
    parser.add_argument("--open", action="store_true", help="also open the page in the browser")
    parser.add_argument("--add-icon", action="store_true", help="add an icon that starts paper_cut, and stop")
    args = parser.parse_args()
    if args.add_icon:
        from .icon import add_icon

        print(f"Added paper_cut to {add_icon()}.")
        return
    if sys.stdout is None or sys.stderr is None or (args.open and not sys.stdout.isatty()):
        # Started from an icon: there is no terminal, so keep the messages in a file.
        HOME.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(HOME / "paper_cut.log", "a", encoding="utf-8", buffering=1)
    # Trust the certificates the system trusts, so company networks work.
    truststore.inject_into_ssl()
    path = args.config or DEFAULT_PATH
    computer = this_computer(HOME)
    try:
        config = load_config(path, required=args.config is not None)
    except ConfigError as exc:
        sys.exit(f"paper_cut: {exc}")
    port = args.port or config.app.port
    if args.open and already_running(port):
        webbrowser.open(f"http://127.0.0.1:{port}")
        return
    if args.open and port_in_use(port):
        port = free_port()  # another program has it, and nobody would see an error message
    data = args.data or (Path(os.environ["PAPER_CUT_DATA"]) if os.environ.get("PAPER_CUT_DATA")
                         else config.app.data)
    data.mkdir(parents=True, exist_ok=True)
    store = Store(data)
    saved = store.settings().get("model")
    named = set(config.models) if path.exists() else {"openai"}  # openai: PAPER_CUT_MODEL
    config.models = {**config.models, **{name: p for name, p in (
        paid_profiles() | leaderboard.downloaded(saved)).items() if name not in config.models}}
    try:
        choice, note = startup_choice(config, args.use, saved)
    except KeyError:
        sys.exit(f"paper_cut: --use {args.use}: no such model. The config has: {', '.join(config.models)}")
    if note:
        print(note, flush=True)
    models = build_models(config, data / "llama-server.log")
    models.extra.update(config.models.keys() - named)
    atexit.register(models.close)
    print(f"paper_cut is at http://127.0.0.1:{port}  (data in {data})", flush=True)
    if args.use or path.exists() or saved in config.models or os.environ.get("PAPER_CUT_MODEL"):
        models.switch(choice)
        where = "on this computer" if models.current.local else f"the paper is sent to {models.current.company.maker}"
        print(f"The model is {models.current.label} ({where}).", flush=True)
    else:
        models.chosen = False
        print("Open this address in your browser to choose a model.", flush=True)

    def quit() -> None:
        server.should_exit = True

    server = uvicorn.Server(uvicorn.Config(
        create_app(store, models, computer, quit), host="127.0.0.1", port=port, log_level="warning",
        timeout_graceful_shutdown=3))
    if args.open:
        threading.Thread(target=open_when_ready, args=(port,), daemon=True).start()
    server.run()


def main_window() -> None:
    """Entry point of the icon on Windows, which has no console: like "paper-cut --open"."""
    sys.argv.append("--open")
    main()


if __name__ == "__main__":
    main()
