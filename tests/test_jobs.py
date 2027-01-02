import json
import threading

from paper_cut.jobs import Jobs


def test_a_running_job_is_joined_or_refused_and_a_finished_one_is_forgotten():
    gate = threading.Event()

    def work():
        yield "a"
        gate.wait(5)
        return {"ok": 1}

    jobs = Jobs()
    job = jobs.start(("k",), work)
    assert jobs.start(("k",), work) is job
    assert jobs.start(("k",), work, join=False) is None
    assert jobs.running_job(("k",)) is job

    gate.set()
    events = [json.loads(line) for line in job.events()]
    assert events[0] == {"type": "text", "text": "a"}
    assert events[-1] == {"type": "done", "result": {"ok": 1}}
    assert jobs.running_job(("k",)) is None
    gate.clear()
    assert jobs.start(("k",), work) is not job
    gate.set()
