"""Model calls that keep running, and are saved, even if the browser goes away.

Each job runs in its own thread. Any number of requests can follow one job, and each
gets all of its text from the start.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Iterator

from .llm import LlmError

log = logging.getLogger(__name__)


class Job:
    """Runs *work* in a thread. *work* yields text and returns the final result.

    When the job ends, either result is set, or error holds a message meant for the user.
    """

    def __init__(self, work: Callable) -> None:
        self._parts: list[str] = []
        self._changed = threading.Condition()
        self.result: dict | None = None
        self.error: str | None = None
        threading.Thread(target=self._run, args=(work,), daemon=True).start()

    @property
    def finished(self) -> bool:
        """True once the job has a result or an error."""
        return self.result is not None or self.error is not None

    def _run(self, work: Callable) -> None:
        """Run *work* to the end, collecting its text, then its result or its error."""
        result, error = None, None
        try:
            stream = work()
            while True:
                try:
                    part = next(stream)
                except StopIteration as stop:
                    result = stop.value or {}
                    break
                with self._changed:
                    self._parts.append(part)
                    self._changed.notify_all()
        except LlmError as exc:
            error = str(exc)
        except Exception:
            log.exception("Job failed")
            error = "Something went wrong inside the app. The terminal shows the details."
        with self._changed:
            self.result, self.error = result, error
            self._changed.notify_all()

    def events(self) -> Iterator[str]:
        """One JSON object per line: text as it arrives, then the result or an error.

        The types are text, waiting (sent every 10 seconds while nothing arrives), done and
        error. A follower that starts late still gets all the text.
        """
        sent = 0
        while True:
            with self._changed:
                self._changed.wait_for(lambda: len(self._parts) > sent or self.finished, timeout=10)
                text = "".join(self._parts[sent:])
                sent = len(self._parts)
                finished = self.finished
            if text:
                yield json.dumps({"type": "text", "text": text}) + "\n"
            elif not finished:
                yield json.dumps({"type": "waiting"}) + "\n"
            if finished:
                last = {"type": "error", "message": self.error} if self.error else {
                    "type": "done", "result": self.result}
                yield json.dumps(last) + "\n"
                return


class Jobs:
    """At most one running job per key, so two requests never pay for the same work."""

    def __init__(self) -> None:
        self._jobs: dict[tuple, Job] = {}
        self._lock = threading.Lock()

    def start(self, key: tuple, work: Callable, join: bool = True) -> Job | None:
        """The running job for *key*, or a new job that runs *work* if there is none.

        With *join* false, a job that is already running is not shared: None is returned.
        """
        with self._lock:
            # Forget finished jobs, so their text does not pile up in memory.
            self._jobs = {k: j for k, j in self._jobs.items() if not j.finished}
            job = self._jobs.get(key)
            if job is not None:
                return job if join else None
            job = self._jobs[key] = Job(work)
            return job

    def running_job(self, key: tuple) -> Job | None:
        """The job for *key* if it is still running, else None."""
        with self._lock:
            job = self._jobs.get(key)
            return job if job is not None and not job.finished else None

    def any_running(self) -> bool:
        """True while any model call is still running."""
        with self._lock:
            return any(not j.finished for j in self._jobs.values())
