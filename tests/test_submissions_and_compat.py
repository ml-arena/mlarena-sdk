"""SDK 2.0 wire + Python-compat tests.

Covers what the challenge/submission rename changed:

* every participant method hits `/api/submissions/...` with `submission_*`
  payload keys, and the authoring/public methods hit `/api/challenges`,
  `/api/creator_challenge`, `/api/challenge_tags`, `/api/leaderboard/challenge`;
* `submit()` returns exactly `{"submission_id", "deploy"}`;
* the old Python names (methods and keyword arguments) still work, warn, and
  send only the new wire.

Same fake transport idea as `test_course_content.py`: the client's single HTTP
chokepoint (`MLArenaClient._request`) is replaced by a recorder.
"""
import os
import re
import sys
import tempfile
import warnings

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import mlarena
from mlarena import client as client_module
from mlarena.client import MLArenaClient
from mlarena.exceptions import (
    AuthenticationError,
    ChallengeNotFoundError,
    CompetitionNotFoundError,
    MLArenaError,
    NotFoundError,
    PermissionDeniedError,
    SubmissionError,
    SubmissionNotFoundError,
)

SDK_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, content=b""):
        self.status_code = status_code
        self._json = {} if json_data is None else json_data
        self.text = ""
        self.content = content

    def json(self):
        return self._json

    def iter_content(self, chunk_size=1):
        """Streamed downloads (`download_submission_file`) read the body this
        way; one chunk is enough to prove the bytes land unmodified."""
        yield self.content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError(f"unexpected raise_for_status {self.status_code}")


class Recorder:
    def __init__(self, router=None):
        self.calls = []
        self.router = router

    def __call__(self, method, url, **kwargs):
        path = url.split("/api", 1)[1]
        self.calls.append({"method": method, "path": path, **kwargs})
        if self.router is not None:
            result = self.router(method, path, kwargs)
            if result is not None:
                return FakeResponse(*result)
        return FakeResponse(200, {"ok": True})

    @property
    def last(self):
        return self.calls[-1]


def make_client(router=None, scope="user"):
    c = mlarena.connect(
        api_key=f"mlk_{scope}_abcd1234_deadbeef0000",
        base_url="https://example.com",
    )
    rec = Recorder(router)
    c._request = rec
    return c, rec


def _tmp_file(d, name, content=b"x = 1\n"):
    path = os.path.join(d, name)
    with open(path, "wb") as fh:
        fh.write(content)
    return path


# --------------------------------------------------------------------------- #
# Submissions — routes and payload keys
# --------------------------------------------------------------------------- #


def test_create_submission_route_and_body():
    c, rec = make_client(lambda *_: (201, {"submission_id": 11}))
    out = c.create_submission(4, "my-sub")
    assert out == {"submission_id": 11}
    assert rec.last["method"] == "POST"
    assert rec.last["path"] == "/submissions/challenge/4"
    assert rec.last["json"] == {"submission_name": "my-sub"}

    c.create_submission(4, "copy", copy_from_submission_id=9)
    assert rec.last["json"] == {"submission_name": "copy",
                                "copy_from_submission_id": 9}


def test_create_submission_error_is_submission_error():
    c, _ = make_client(lambda *_: (400, {"error": "bad"}))
    try:
        c.create_submission(4, "x")
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert "create_submission failed: bad" in str(exc)


def test_submission_file_routes():
    c, rec = make_client(lambda m, p, k: (200, {"content": "src"})
                         if p.endswith("/content") else (200, {"status": "ok"}))
    with tempfile.TemporaryDirectory() as d:
        c.upload_submission_file(4, 11, _tmp_file(d, "agent.py"))
    assert (rec.last["method"], rec.last["path"]) == ("PUT", "/submissions/challenge/4/11/file")
    assert rec.last["files"]["file"][0] == "agent.py"

    c.list_submission_files(4, 11)
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/challenge/4/11/file")

    assert c.get_submission_file_content(4, 11, "agent.py") == "src"
    assert rec.last["path"] == "/submissions/challenge/4/11/file/agent.py/content"

    c.update_submission_file_content(4, 11, "agent.py", "print(1)")
    assert (rec.last["method"], rec.last["path"]) == ("PUT", "/submissions/challenge/4/11/file")
    assert rec.last["files"]["file"][0] == "agent.py"

    c.delete_submission_file(4, 11, "old.py")
    assert (rec.last["method"], rec.last["path"]) == ("PUT", "/submissions/challenge/4/11/file")
    assert rec.last["data"] == {"delete_file": "old.py"}


def test_a_bundle_of_a_missing_path_is_refused_before_any_request():
    c, rec = make_client()
    with pytest.raises(SubmissionError, match="File not found: nowhere"):
        c.upload_submission_bundle(4, 11, "nowhere")
    assert rec.calls == []


def test_submission_deploy_delete_routes():
    c, rec = make_client()
    c.deploy_submission(4, 11)
    assert (rec.last["method"], rec.last["path"]) == ("PUT", "/submissions/challenge/4/11/deploy")
    c.submission_deploy_status(4, 11)
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/challenge/4/11/deploy")
    c.delete_submission(4, 11)
    assert (rec.last["method"], rec.last["path"]) == ("DELETE", "/submissions/challenge/4/11")


def test_submission_page_read_routes():
    """The four routes of the submission's page, keyed by the submission
    alone (4.6.0)."""
    c, rec = make_client()
    c.submission(11)
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/submission/11")

    c.submission_runs(11)
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/submission/11/runs")
    # Only the paging is sent by default: no filter key the caller left out.
    assert rec.last["params"] == {"offset": 0, "limit": 20}
    c.submission_runs(11, deploy_id=9, is_test=False, offset=20, limit=5)
    assert rec.last["params"] == {"offset": 20, "limit": 5, "deploy_id": 9,
                                  "is_test": "false"}

    c.submission_deploys(11)
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/submission/11/deploys")


def test_update_submission_sends_only_the_keys_passed():
    c, rec = make_client(lambda *_: (200, {"id": 11, "is_public": True}))
    out = c.update_submission(11, submission_name="v2", is_public=True)
    assert (rec.last["method"], rec.last["path"]) == ("PATCH", "/submissions/submission/11")
    assert rec.last["json"] == {"submission_name": "v2", "is_public": True}
    assert out == {"id": 11, "is_public": True}

    c.rename_submission(11, "v3")
    assert (rec.last["method"], rec.last["path"]) == ("PATCH", "/submissions/submission/11")
    assert rec.last["json"] == {"submission_name": "v3"}

    c.set_submission_visibility(11, False)
    assert (rec.last["method"], rec.last["path"]) == ("PATCH", "/submissions/submission/11")
    assert rec.last["json"] == {"is_public": False}


def test_a_deleted_submission_cannot_be_updated():
    c, _ = make_client(lambda *_: (409, {"error": "Cannot change a deleted submission"}))
    try:
        c.rename_submission(11, "v2")
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert str(exc) == "update_submission failed: Cannot change a deleted submission"
        assert exc.status_code == 409


def test_a_chat_submission_delete_is_a_409_with_the_kernel():
    body = {"error": "A chat challenge's submission is the team's score line "
                     "and cannot be deleted.", "kernel_version": "chat_v1"}
    c, _ = make_client(lambda *_: (409, body))
    try:
        c.delete_submission(4, 11)
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert exc.status_code == 409
        assert exc.body["kernel_version"] == "chat_v1"


def test_runtime_reads_are_the_challenge_and_the_submission():
    """`runtime_options()` reads the challenge's `runtime_options`,
    `agent_runtime()` the submission's `agent_runtime`: the two GET routes of
    their own are gone (4.6.0). The write keeps its route."""
    def router(m, p, k):
        if p == "/challenges/4":
            return (200, {"runtime_options": [{"id": 3, "language": "python"}]})
        if p == "/submissions/submission/11":
            return (200, {"agent_runtime": {"id": 3}})
        return (200, {"message": "ok"})
    c, rec = make_client(router)
    opts = c.runtime_options(4)
    rows = opts.to_dict("records") if hasattr(opts, "to_dict") else opts
    assert rows == [{"id": 3, "language": "python"}]
    assert rec.last["path"] == "/challenges/4"
    assert c.agent_runtime(11) == {"id": 3}
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/submission/11")
    c.set_agent_runtime(11, 3)
    assert (rec.last["method"], rec.last["path"]) == ("PUT", "/submissions/agent_runtime/11")
    assert rec.last["json"] == {"docker_image_agent_runtime_id": 3}


def test_agent_runtime_is_none_for_a_submission_without_agent_container():
    # A file_v1 / chat_v1 submission pins no runtime: the key is null.
    c, _rec = make_client(lambda *_: (200, {"agent_runtime": None}))
    assert c.agent_runtime(11) is None


def test_submission_file_download_and_copyable_routes():
    """Parity with the console: the download button and the "copy an
    existing submission" picker. A report is a plain file of the submission
    (README.md, *.pdf): there is no docs route or method any more."""
    c, rec = make_client(lambda m, p, k: (200, None, b"\x80weights")
                         if p.endswith("/file/model.pt") else None)
    with tempfile.TemporaryDirectory() as d:
        out = c.download_submission_file(4, 11, "model.pt", dest_dir=d)
        assert (rec.last["method"], rec.last["path"]) == (
            "GET", "/submissions/challenge/4/11/file/model.pt")
        # Bytes, not decoded text: this is how weights come back out.
        with open(out, "rb") as fh:
            assert fh.read() == b"\x80weights"

    c.copyable_submissions()
    assert (rec.last["method"], rec.last["path"]) == (
        "GET", "/submissions/copyable_submissions")

    assert not hasattr(MLArenaClient, "upload_submission_docs")
    assert not hasattr(MLArenaClient, "delete_submission_docs")


def test_new_submission_methods_map_errors_like_their_neighbours():
    c, _ = make_client(lambda *_: (500, {"error": "boom"}))
    for label, call in (
        ("download_submission_file",
         lambda: c.download_submission_file(4, 11, "model.pt", dest_dir=tempfile.mkdtemp())),
        ("copyable_submissions", lambda: c.copyable_submissions()),
        ("submission", lambda: c.submission(11)),
        ("update_submission", lambda: c.update_submission(11, is_public=True)),
        ("submission_runs", lambda: c.submission_runs(11)),
        ("submission_deploys", lambda: c.submission_deploys(11)),
    ):
        try:
            call()
            raise AssertionError(f"expected SubmissionError from {label}")
        except SubmissionError as exc:
            assert f"{label} failed: boom" in str(exc)


# --------------------------------------------------------------------------- #
# tail_logs()
# --------------------------------------------------------------------------- #


class FakeClock:
    """Stands in for the module's `time`: no real waiting, and a monotonic
    clock that only advances when the generator sleeps."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def with_fake_clock(fn):
    clock = FakeClock()
    real = client_module.time
    client_module.time = clock
    try:
        return fn()
    finally:
        client_module.time = real


_ATTEMPT = {"id": 9, "created_at_ts": None, "status": "running",
            "finished_at_ts": None, "failure_message": None,
            "failure_owner": None}


def _sub(status, message=None, *, is_settled, latest_deploy=_ATTEMPT, **extra):
    """A `submission()` reply with the keys `tail_logs` / `submit` read."""
    return {"id": 11, "challenge_id": 4, "status": status,
            "last_status_message": message, "is_settled": is_settled,
            "latest_deploy": latest_deploy,
            "queue_info": {"queue_position": None, "queue_total": None,
                           "created_at_ts": None, "in_queue_for_second": None},
            **extra}


def _tail_router(*polls):
    """Fake backend for `tail_logs`: each poll is `(submission, runs)`, the
    `submission()` reply and the runs `/runs` answers for that poll (newest
    first, as the route pages them). The last poll repeats."""
    state = {"poll": -1}

    def router(method, path, kwargs):
        if path == "/submissions/submission/11":
            state["poll"] = min(state["poll"] + 1, len(polls) - 1)
            return (200, polls[state["poll"]][0])
        if path == "/submissions/submission/11/runs":
            # The latest attempt's runs, the page the route allows at most.
            assert kwargs["params"] == {"offset": 0, "limit": 100, "deploy_id": 9}
            runs = polls[state["poll"]][1]
            return (200, {"runs": runs, "total": len(runs),
                          "retention_days": 365, "challenge_context": {}})
        raise AssertionError(f"unexpected {method} {path}")
    return router


def _run(simulation_result_id=1, **fields):
    return {"simulation_result_id": simulation_result_id, **fields}


def test_tail_logs_stops_on_is_settled():
    c, rec = make_client(_tail_router(
        (_sub("active", "done", is_settled=True, latest_deploy=None), [])))
    lines = list(c.tail_logs(4, 11))
    assert lines == ["[active] done"]
    assert rec.last["path"] == "/submissions/submission/11"


def test_tail_logs_returns_on_a_never_deployed_submission():
    """`created` is settled — nothing is running on the row. Before the server
    answered that, the client's own terminal list did not contain `created`
    and the loop never ended. Without an attempt there are no runs to ask
    for."""
    c, rec = make_client(_tail_router(
        (_sub("created", is_settled=True, latest_deploy=None), [])))
    assert with_fake_clock(lambda: list(c.tail_logs(4, 11))) == ["[created]"]
    assert len(rec.calls) == 1


def test_tail_logs_refuses_a_submission_of_another_challenge():
    c, _ = make_client(_tail_router(
        (_sub("active", is_settled=True, challenge_id=5), [])))
    try:
        list(c.tail_logs(4, 11))
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert str(exc) == "submission 11 belongs to challenge 5, not 4"


def test_tail_logs_does_not_repeat_unchanged_run_lines():
    running = (_sub("deploy_run", "running", is_settled=False), [
        _run(job_status="running", env_error_type=None, submission_results=[
            {"submission_id": 11, "agent_nb_steps": 5, "score": 1.0,
             "game_outcome": None, "agent_error_type": None},
        ]),
    ])
    c, _ = make_client(_tail_router(
        running, running, running,
        (_sub("active", "done", is_settled=True), []),
    ))
    lines = with_fake_clock(lambda: list(c.tail_logs(4, 11)))

    assert lines == [
        "[deploy_run] running",
        "  run: job_status=running steps=5 score=1.0 outcome=None",
        "[active] done",
    ], lines


def test_tail_logs_prints_the_attempts_runs_oldest_first():
    """The route pages newest first; the log reads in the order they ran."""
    def run(simulation_result_id, steps):
        return _run(simulation_result_id, job_status="completed",
                    env_error_type=None, submission_results=[
                        {"submission_id": 11, "agent_nb_steps": steps,
                         "score": 1.0, "game_outcome": None,
                         "agent_error_type": None}])
    c, _ = make_client(_tail_router(
        (_sub("active", "done", is_settled=True), [run(2, 20), run(1, 10)])))
    assert list(c.tail_logs(4, 11)) == [
        "[active] done",
        "  run: job_status=completed steps=10 score=1.0 outcome=None",
        "  run: job_status=completed steps=20 score=1.0 outcome=None",
    ]


def test_tail_logs_emits_a_run_line_again_when_it_changes():
    """A run is the one `RunResult` model: `job_status` and `env_error_type`
    are the run's, the caller's steps / reward / errors are on *their own*
    `submission_results` row — the one whose `submission_id` is theirs, not
    the first one (here an opponent's, whose failure must not be printed).
    The env's message is the staff's (null on a participant read), so the
    env line has no message."""
    def poll(steps, job_status, agent_error, env_error):
        return (_sub("deploy_run", "running", is_settled=False), [
            _run(job_status=job_status, env_error_type=env_error,
                 env_error_message=None, submission_results=[
                     {"submission_id": 12, "agent_nb_steps": 3,
                      "score": 0.0, "game_outcome": "loser",
                      "agent_error_type": "oom_killed",
                      "agent_error_message": None},
                     {"submission_id": 11, "agent_nb_steps": steps,
                      "score": 1.0, "game_outcome": None,
                      "agent_error_type": agent_error,
                      "agent_error_message": "boom" if agent_error else None},
                 ]),
        ])

    c, _ = make_client(_tail_router(
        poll(5, "running", None, None),
        poll(9, "completed", "code_error", None),
        poll(9, "completed", "code_error", "crash"),
        (_sub("deploy_failed", "crash", is_settled=True), []),
    ))
    lines = with_fake_clock(lambda: list(c.tail_logs(4, 11)))

    assert lines == [
        "[deploy_run] running",
        "  run: job_status=running steps=5 score=1.0 outcome=None",
        "  run: job_status=completed steps=9 score=1.0 outcome=None",
        "    agent error[code_error]: boom",
        "  run: job_status=completed steps=9 score=1.0 outcome=None",
        "    agent error[code_error]: boom",
        "    env error[crash]",
        "[deploy_failed] crash",
    ], lines


def test_tail_logs_names_the_platforms_cause_on_a_failed_run_only():
    """A run the platform lost says why on the job (`job_error_type`); a
    `pending` retry carries the previous attempt's cause, which is not a
    failure of this run and is not printed."""
    def poll(job_status):
        return (_sub("deploy_run", "running", is_settled=False), [
            _run(job_status=job_status, job_error_type="pod_failed",
                 job_error_message="ImagePullBackOff",
                 env_error_type=None, env_error_message=None,
                 submission_results=[
                     {"submission_id": 11, "agent_nb_steps": None,
                      "score": None, "game_outcome": "incomplete",
                      "agent_error_type": None, "agent_error_message": None},
                 ]),
        ])

    c, _ = make_client(_tail_router(
        poll("pending"), poll("failed"),
        (_sub("deploy_failed", "lost", is_settled=True), []),
    ))
    lines = with_fake_clock(lambda: list(c.tail_logs(4, 11)))

    assert lines == [
        "[deploy_run] running",
        "  run: job_status=pending steps=None score=None outcome=incomplete",
        "  run: job_status=failed steps=None score=None outcome=incomplete",
        "    job error[pod_failed]: ImagePullBackOff",
        "[deploy_failed] lost",
    ], lines


def test_tail_logs_fails_loudly_on_another_run_shape():
    """The 2.x flat run (`error_type` next to `agent_nb_steps`) is gone from
    the server. A backend still serving it — or any run without
    `submission_results` — must raise here, not print `steps=None` forever."""
    c, _ = make_client(_tail_router(
        (_sub("deploy_run", "running", is_settled=False),
         [_run(job_status="running", agent_nb_steps=5, error_type=None)])))
    try:
        with_fake_clock(lambda: list(c.tail_logs(4, 11)))
        raise AssertionError("expected KeyError")
    except KeyError as exc:
        assert exc.args == ("submission_results",)


def test_tail_logs_says_hidden():
    """A run whose agent output the challenge withholds from you (an
    evaluation run with `hide_agent_output_on_evaluation`, D8) serves no
    message and `agent_output_hidden: true` on your row: the agent line says
    so, rather than reading like a run that recorded no detail. A row with
    no message that is not hidden keeps the bare line."""
    def run(simulation_result_id, hidden):
        return _run(simulation_result_id, job_status="completed",
                    env_error_type=None, env_error_message=None,
                    job_error_type=None, submission_results=[
                        {"submission_id": 11, "agent_nb_steps": 1,
                         "score": None, "game_outcome": None,
                         "agent_error_type": "code_error",
                         "agent_error_message": None,
                         "agent_output_hidden": hidden}])
    c, _ = make_client(_tail_router(
        (_sub("deploy_failed", "failed", is_settled=True),
         [run(2, True), run(1, False)])))
    assert list(c.tail_logs(4, 11)) == [
        "[deploy_failed] failed",
        "  run: job_status=completed steps=1 score=None outcome=None",
        "    agent error[code_error]",
        "  run: job_status=completed steps=1 score=None outcome=None",
        "    agent error[code_error]: (hidden on evaluation runs in this challenge)",
    ]


def test_tail_logs_raises_on_timeout_instead_of_returning_silently():
    c, _ = make_client(_tail_router(
        (_sub("deploy_run", "running", is_settled=False), [])))
    try:
        with_fake_clock(lambda: list(
            c.tail_logs(4, 11, poll_sec=5.0, timeout_sec=10.0)))
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert "timed out after 10.0s" in str(exc)
        assert "still 'deploy_run'" in str(exc)
        assert "submission(11)" in str(exc)


# --------------------------------------------------------------------------- #
# submit() / status()
# --------------------------------------------------------------------------- #


# The keys `submit()` reads off `challenge()` before it creates anything.
_CODE_CHALLENGE = {
    "status": "started",
    "entry_filename": "agent.py",
    "max_upload_files": 3,
    "max_upload_size_bytes": 1024,
    "runtime_options": [
        {"id": 6, "name": "python", "language": "python", "framework": "none"},
        {"id": 7, "name": "torch", "language": "python", "framework": "torch"}],
}


def _submit_router(is_deployable=True):
    """Fake backend for submit(): `submission()` answers with the block."""
    def router(method, path, kwargs):
        if method == "POST" and path == "/submissions/challenge/4":
            return (201, {"submission_id": 11, "status": "created"})
        if path == "/challenges/4":
            return (200, _CODE_CHALLENGE)
        if path.endswith("/file"):
            return (200, {"message": "File operation successful",
                          "validation_message": "bad name"})
        if path == "/submissions/submission/11":
            return (200, _sub(
                "upload_validated" if is_deployable else "upload_failed",
                "bad name", is_settled=True, latest_deploy=None,
                phase="upload", status_update_ts=None, is_uploadable=True,
                is_deployable=is_deployable,
            ))
        if path == "/submissions/submission/11/runs":
            return (200, {"runs": [], "total": 0, "retention_days": 365,
                          "challenge_context": {}})
        if path.endswith("/deploy"):
            # 202, as the backend answers an accepted deploy.
            return (202, {"message": "queued"})
        return (200, {"status": "deploy_queue"})
    return router


# `DeployRefusedResponse`: `reason` is always served, null on a quota refusal.
_DEPLOY_409 = {
    "error": "Daily deployment limit (5) reached",
    "deployment_limits": {
        "daily_deploy_limit": 5, "daily_deploys_used": 5,
        "daily_deploys_remaining": 0,
        "next_deploy_available_at": "2026-09-23T00:00:00+00:00",
        "can_deploy": False,
    },
    "active_submission_limits": {
        "max_active_submissions": 3, "active_submissions_count": 1,
        "active_submissions_remaining": 2,
    },
}


def _submit_router_with(deploy=None, after_deploy=None):
    """`_submit_router` whose deploy route answers `deploy` and whose
    `submission()`, once the deploy was called, answers `after_deploy`."""
    base = _submit_router()
    state = {"deployed": False}

    def router(method, path, kwargs):
        if path.endswith("/deploy"):
            state["deployed"] = True
            return deploy if deploy is not None else base(method, path, kwargs)
        if (path == "/submissions/submission/11" and state["deployed"]
                and after_deploy is not None):
            return (200, after_deploy)
        return base(method, path, kwargs)
    return router


class MyAgent:
    def act(self, observation):
        return 0


def test_submit_with_agent_class_returns_submission_id_and_deploy():
    c, rec = make_client(_submit_router())
    out = c.submit(4, agent=MyAgent, runtime="torch")
    assert out == {"submission_id": 11, "deploy": {"message": "queued"}}
    assert rec.calls[2]["json"] == {"docker_image_agent_runtime_id": 7}

    # The challenge is read (runtime, limits) before anything is created.
    seq = [(call["method"], call["path"]) for call in rec.calls]
    assert seq == [
        ("GET", "/challenges/4"),
        ("POST", "/submissions/challenge/4"),
        ("PUT", "/submissions/agent_runtime/11"),
        ("PUT", "/submissions/challenge/4/11/file"),
        ("GET", "/submissions/submission/11"),
        ("PUT", "/submissions/challenge/4/11/deploy"),
    ], seq
    assert rec.calls[1]["json"] == {"submission_name": "MyAgent"}
    assert rec.calls[3]["files"]["file"][0] == "agent.py"

    # status() defaults to the last submission.
    c.status()
    assert rec.last["path"] == "/submissions/submission/11"


def test_submit_with_an_unknown_runtime_name_lists_the_offered_ones():
    c, rec = make_client(_submit_router())
    with pytest.raises(MLArenaError, match="no runtime named 'sklearn'; its runtimes: python, torch"):
        c.submit(4, agent=MyAgent, runtime="sklearn")
    assert not any(call["path"].endswith("/deploy") for call in rec.calls)


def test_submit_with_a_runtime_dict_still_works_but_warns():
    c, rec = make_client(_submit_router())
    with pytest.warns(DeprecationWarning, match='runtime=\"sklearn\"') as caught:
        c.submit(4, agent=MyAgent, runtime={"framework": "torch"})
    assert len(caught) == 1
    assert rec.calls[2]["json"] == {"docker_image_agent_runtime_id": 7}


def test_submit_with_files_uses_submission_name():
    c, rec = make_client(_submit_router())
    with tempfile.TemporaryDirectory() as d:
        f1 = _tmp_file(d, "submission.csv", b"id,y\n1,0\n")
        out = c.submit(4, files=[f1])
        assert rec.calls[1]["json"] == {"submission_name": "submission"}
        c.submit(4, files=[f1], submission_name="named")
        # create, upload, status, deploy — the create body is four calls back.
        assert rec.calls[-4]["json"] == {"submission_name": "named"}
    assert set(out) == {"submission_id", "deploy"}


def test_submit_not_deployable_raises_before_deploy():
    c, rec = make_client(_submit_router(is_deployable=False))
    try:
        c.submit(4, agent=MyAgent)
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert "Submission 11 did not pass upload validation: bad name" in str(exc)
        assert "delete_submission(4, 11)" in str(exc)
        # Not an HTTP refusal: the status payload rides on `.body` instead.
        assert exc.status_code is None
        assert exc.submission_id == 11
        assert exc.body["is_deployable"] is False
    assert not any(call["path"].endswith("/deploy") for call in rec.calls)

    # The submission exists on the server: `status()` must find it. It used
    # to be remembered only after the deploy, so this raised "no previous
    # submission found" right after telling the caller which id to delete.
    assert (c._last_submission_id, c._last_challenge) == (11, 4)
    c.status()
    assert rec.last["path"] == "/submissions/submission/11"


def test_submit_propagates_a_refused_deploy_with_the_servers_limits():
    """A 409 on the deploy is the `SubmissionError` `deploy_submission()`
    raises; the quota blocks the server sent are on `.body`."""
    c, rec = make_client(_submit_router_with(deploy=(409, _DEPLOY_409)))
    try:
        c.submit(4, agent=MyAgent)
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        # The submission exists and is not deployed: the error names it, and
        # how to deploy it later or delete it; nothing is deleted.
        assert str(exc) == (
            "deploy_submission failed: Daily deployment limit (5) reached "
            "(submission 11 was created and is not deployed: deploy it with "
            "deploy_submission(4, 11) or delete it with delete_submission(4, 11))")
        assert exc.submission_id == 11
        assert exc.status_code == 409
        assert exc.body == _DEPLOY_409
        assert exc.body["deployment_limits"]["daily_deploys_remaining"] == 0
        assert exc.body["active_submission_limits"]["active_submissions_remaining"] == 2
    assert (c._last_submission_id, c._last_challenge) == (11, 4)


# submit() checks everything that needs no submission before it creates one:
# a refusal there leaves nothing behind on the server.


def _created(rec):
    return [call for call in rec.calls
            if call["method"] == "POST" and call["path"] == "/submissions/challenge/4"]


def _challenge_router(**overrides):
    """`_submit_router` whose `challenge()` serves `overrides` on top."""
    base = _submit_router()

    def router(method, path, kwargs):
        if path == "/challenges/4":
            return (200, {**_CODE_CHALLENGE, **overrides})
        return base(method, path, kwargs)
    return router


def test_submit_refuses_an_unknown_runtime_before_creating_anything():
    c, rec = make_client(_submit_router())
    with pytest.raises(MLArenaError, match="no runtime named 'pytorch'"):
        c.submit(4, agent=MyAgent, runtime="pytorch")
    with pytest.raises(SubmissionError, match=r"no runtime with id 99; its runtimes: 6 \(python\), 7 \(torch\)"):
        c.submit(4, agent=MyAgent, runtime_id=99)
    assert _created(rec) == []


def test_submit_refuses_a_challenge_that_takes_no_deploy_before_creating_anything():
    for status in ("draft", "stopped", "ended"):
        c, rec = make_client(_challenge_router(status=status))
        with pytest.raises(SubmissionError) as e:
            c.submit(4, agent=MyAgent)
        assert str(e.value) == (
            "This challenge is not open: it takes no new submission now. Nothing was created; "
            "submit(..., deploy=False) creates the submission and uploads its files without deploying.")
        assert _created(rec) == []
    # Without a deploy the status is the server's to judge: the create goes out.
    c, rec = make_client(_challenge_router(status="stopped"))
    out = c.submit(4, agent=MyAgent, deploy=False)
    assert out["deploy"] is None and len(_created(rec)) == 1


def test_submit_refuses_a_path_or_an_instance_as_agent_before_any_request():
    c, rec = make_client(_submit_router())
    with pytest.raises(SubmissionError, match=r"not a path .*files=\['agent.py'\]"):
        c.submit(4, agent="agent.py")
    with pytest.raises(SubmissionError, match="got an instance of MyAgent: pass the class itself"):
        c.submit(4, agent=MyAgent())
    with pytest.raises(SubmissionError, match=r"files= takes a list of paths: files=\['agent.py'\]"):
        c.submit(4, files="agent.py")
    assert rec.calls == []


def test_submit_refuses_agent_on_a_challenge_without_agent_py():
    c, rec = make_client(_challenge_router(entry_filename="submission.csv"))
    with pytest.raises(SubmissionError, match="its submission is 'submission.csv'"):
        c.submit(4, agent=MyAgent)
    assert _created(rec) == []


def test_submit_refuses_files_over_the_served_limits_before_creating_anything():
    c, rec = make_client(_submit_router())  # 3 files, 1024 bytes
    with tempfile.TemporaryDirectory() as d:
        small = [_tmp_file(d, name) for name in ("a.py", "b.py", "c.py")]
        # agent.py, already in every new submission of a code challenge,
        # counts: 3 helpers + agent.py = 4 files.
        with pytest.raises(SubmissionError, match=r"at most 3 file\(s\).*would hold 4"):
            c.submit(4, files=small)
        big = _tmp_file(d, "agent.py", b"x" * 2000)
        with pytest.raises(SubmissionError, match="at most 1024 bytes.*total 2000 bytes"):
            c.submit(4, files=[big])
        with pytest.raises(SubmissionError, match="File not found"):
            c.submit(4, files=[os.path.join(d, "missing.py")])
        os.mkdir(os.path.join(d, "sub"))
        twin = _tmp_file(os.path.join(d, "sub"), "a.py")
        with pytest.raises(SubmissionError, match="Two files share the name a.py"):
            c.submit(4, files=[small[0], twin])
    assert _created(rec) == []


def test_submit_names_ten_files_of_a_folder_over_the_limit():
    c, rec = make_client(_submit_router())  # 3 files
    with tempfile.TemporaryDirectory() as d:
        for name in ("agent.py", *(f"f{n:02}.py" for n in range(30))):
            _tmp_file(d, name)
        with pytest.raises(SubmissionError) as raised:
            c.submit(4, folder=d)
    listed = ", ".join(["agent.py", *(f"f{n:02}.py" for n in range(9)), "…"])
    assert f"would hold 31 ({listed})" in str(raised.value)
    assert _created(rec) == []


def test_submit_names_the_submission_when_an_upload_is_refused_after_the_create():
    base = _submit_router()

    def router(method, path, kwargs):
        if path.endswith("/file"):
            return (400, {"error": "Total upload size exceeds 1 MB limit"})
        return base(method, path, kwargs)

    c, rec = make_client(router)
    with pytest.raises(SubmissionError) as raised:
        c.submit(4, agent=MyAgent)
    assert raised.value.submission_id == 11
    assert raised.value.status_code == 400
    assert "Total upload size exceeds 1 MB limit (submission 11 was created" in str(raised.value)
    assert "delete_submission(4, 11)" in str(raised.value)
    # Nothing is deleted for the caller.
    assert not any(call["method"] == "DELETE" for call in rec.calls)


def test_submit_uploads_the_class_source_only():
    # `inspect.getsource(cls)`: the class body, not the module around it.
    uploaded = {}
    base = _submit_router()

    def router(method, path, kwargs):
        if path.endswith("/file"):
            name, fh = kwargs["files"]["file"]
            uploaded[name] = fh.read().decode()
        return base(method, path, kwargs)

    c, _ = make_client(router)
    c.submit(4, agent=MyAgent)
    assert uploaded["agent.py"].startswith("class MyAgent:"), uploaded
    assert "import" not in uploaded["agent.py"]


def _deploy_failed_status(failure_message, last_status_message="deploy failed",
                          failure_owner=None):
    return _sub(
        "deploy_failed", last_status_message, is_settled=True,
        latest_deploy={"id": 9, "created_at_ts": None, "status": "failed",
                       "finished_at_ts": None,
                       "failure_message": failure_message,
                       "failure_owner": failure_owner},
        phase="deployment", status_update_ts=None, is_uploadable=True,
        is_deployable=True,
    )


def test_submit_wait_raises_when_the_deploy_fails():
    """`wait=True` used to return `{"status": <deploy_failed block>}` as if
    the deploy had succeeded, while the upload half of the same call raised.
    The attempt's own reason is the message; the final payload is `.body`."""
    final = _deploy_failed_status("Traceback: ModuleNotFoundError: torch")
    c, rec = make_client(_submit_router_with(after_deploy=final))
    try:
        with_fake_clock(lambda: c.submit(4, agent=MyAgent, wait=True))
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert str(exc) == "Traceback: ModuleNotFoundError: torch"
        assert exc.status_code is None
        assert exc.submission_id == 11
        assert exc.body == final
    assert rec.last["path"] == "/submissions/submission/11"


def test_submit_wait_names_the_failure_owner_when_the_verdict_says():
    """`latest_deploy.failure_owner` (4.1.0) says who the verdict blames; the
    raised message carries it after the reason, and a legacy verdict with no
    owner (None) keeps the bare reason (the test above)."""
    final = _deploy_failed_status("Traceback: ModuleNotFoundError: torch",
                                  failure_owner="participant")
    c, _ = make_client(_submit_router_with(after_deploy=final))
    try:
        with_fake_clock(lambda: c.submit(4, agent=MyAgent, wait=True))
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert str(exc) == ("Traceback: ModuleNotFoundError: torch "
                            "(failure_owner: participant)")
        assert exc.body["latest_deploy"]["failure_owner"] == "participant"


def test_submit_wait_falls_back_to_the_status_message_without_a_failure_message():
    final = _deploy_failed_status(None, last_status_message="machine gone")
    c, _ = make_client(_submit_router_with(after_deploy=final))
    try:
        with_fake_clock(lambda: c.submit(4, agent=MyAgent, wait=True))
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert str(exc) == "machine gone"
        assert exc.body["status"] == "deploy_failed"


def test_submit_without_wait_returns_as_soon_as_the_deploy_is_accepted():
    """Default behaviour is unchanged: no extra status poll after the deploy."""
    c, rec = make_client(_submit_router())
    out = c.submit(4, agent=MyAgent)
    assert set(out) == {"submission_id", "deploy"}
    assert rec.calls[-1]["path"] == "/submissions/challenge/4/11/deploy"


def test_submit_wait_polls_until_settled_and_returns_the_status():
    c, rec = make_client(_submit_router())
    out = with_fake_clock(lambda: c.submit(4, agent=MyAgent, wait=True))

    assert set(out) == {"submission_id", "deploy", "status"}
    assert out["status"]["is_settled"] is True
    # The wait is a client-side composition of the public routes — no new
    # endpoint: after the deploy it only reads the submission again.
    paths = [call["path"] for call in rec.calls]
    after_deploy = paths[paths.index("/submissions/challenge/4/11/deploy") + 1:]
    assert after_deploy == ["/submissions/submission/11"] * 2, after_deploy


def test_status_requires_ids():
    c, rec = make_client()
    try:
        c.status()
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert "submission_id is required" in str(exc)
    c.status(submission_id=5)
    assert rec.last["path"] == "/submissions/submission/5"


# --------------------------------------------------------------------------- #
# Challenges — routes and payload keys
# --------------------------------------------------------------------------- #


def test_challenge_read_routes():
    def router(m, p, k):
        if p == "/challenges/":
            return (200, {"items": [], "metadata": {}})
        if p.startswith("/leaderboard/"):
            return (200, {**_ENVELOPE, "leaders": []})
        return (200, {"datasets": []})
    c, rec = make_client(router)
    c.challenges()
    assert rec.last["path"] == "/challenges/"
    # The catalog filter is the route's own value set: "started" | "all".
    assert rec.last["params"]["status"] == "started"
    c.challenges(page=1, status="all")
    assert rec.last["path"] == "/challenges/"
    assert rec.last["params"]["status"] == "all"
    # The list route surfaces the caller's enrolled-course challenges on
    # page 1 and, for admins, unstarted ones: the token must travel.
    assert rec.last["headers"]["Authorization"].startswith("Bearer ")
    c.challenge(4)
    assert rec.last["path"] == "/challenges/4"
    # Public route, but a non-public course challenge is only visible to the
    # caller the backend can identify: the token must travel.
    assert rec.last["headers"]["Authorization"].startswith("Bearer ")
    c.datasets(4)
    assert rec.last["path"] == "/challenges/4/datasets"
    c.replays(4)
    assert rec.last["path"] == "/challenges/4/replays"
    c.leaderboard(4)
    assert rec.last["path"] == "/leaderboard/challenge/4"
    # Same: `is_my_submission` is computed from the caller the token names. It
    # was always False over the SDK because no token was sent.
    assert rec.last["headers"]["Authorization"].startswith("Bearer ")



def _dataset_client(*datasets):
    """`datasets()` answers one dataset per argument (a list of file labels);
    every signed URL answers the same bytes. Returns the client and the URLs
    it fetched. (`Recorder` splits on "/api", which the R2 URLs lack.)"""
    payload = {"datasets": [
        {"id": i, "label": f"D{i}", "description": None, "files": [
            {"id": 10 * i + j, "label": label,
             "download_url": f"https://r2.example/{i}/{j}", "file_size_bytes": 5}
            for j, label in enumerate(labels)]}
        for i, labels in enumerate(datasets)]}
    fetched = []

    def request(method, url, **kwargs):
        fetched.append(url)
        if url.endswith("/api/challenges/4/datasets"):
            return FakeResponse(200, payload)
        return FakeResponse(200, content=b"bytes")

    c = mlarena.connect(api_key="mlk_user_abcd1234_deadbeef0000",
                        base_url="https://example.com")
    c._request = request
    return c, fetched


def test_download_dataset_refuses_a_label_that_is_not_a_file_name():
    with tempfile.TemporaryDirectory() as root:
        dest = os.path.join(root, "out")
        for bad in ("../escape.txt", os.path.join(root, "abs_escape.txt"),
                    "..\\evil.txt", "a/b.csv", "..", ".", ""):
            c, fetched = _dataset_client(["train.csv"], [bad])
            with pytest.raises(MLArenaError) as raised:
                c.download_dataset(4, dest)
            assert repr(bad) in str(raised.value)
            # Refused before any file is fetched or written.
            assert fetched == ["https://example.com/api/challenges/4/datasets"]
            assert sorted(os.listdir(root)) in ([], ["out"])
            assert not os.path.exists(dest) or os.listdir(dest) == []


def test_download_dataset_refuses_a_label_with_a_drive():
    """On Windows `os.path.join(dest, "C:numpy.py")` is `C:numpy.py`, outside
    `dest`; `train.csv:stream` writes an NTFS stream."""
    with tempfile.TemporaryDirectory() as root:
        dest = os.path.join(root, "out")
        for bad in ("C:numpy.py", "train.csv:stream", ":"):
            c, fetched = _dataset_client(["train.csv"], [bad])
            with pytest.raises(MLArenaError) as raised:
                c.download_dataset(4, dest)
            assert repr(bad) in str(raised.value)
            assert fetched == ["https://example.com/api/challenges/4/datasets"]
            assert not os.path.exists(dest) or os.listdir(dest) == []


def test_download_dataset_refuses_two_files_of_one_name():
    c, fetched = _dataset_client(["train.csv"], ["train.csv"])
    with tempfile.TemporaryDirectory() as d:
        with pytest.raises(MLArenaError) as raised:
            c.download_dataset(4, d)
        assert "'train.csv'" in str(raised.value)
        assert fetched == ["https://example.com/api/challenges/4/datasets"]
        assert os.listdir(d) == []


def test_download_dataset_writes_each_file_under_its_label():
    c, _ = _dataset_client(["train.csv", "test.csv"])
    with tempfile.TemporaryDirectory() as d:
        assert c.download_dataset(4, d) == [os.path.join(d, "train.csv"),
                                            os.path.join(d, "test.csv")]


_REWARD_SPEC = {
    "key": "reward", "label": "Reward", "source": "score", "agg": "mean",
    "order": "desc", "format": "number", "unit": None, "precision": 2,
    "is_ranking": True, "visible": True,
}

_CHALLENGE_BLOCK = {
    "challenge_id": 4, "metrics": [_REWARD_SPEC], "window_days": None,
    "has_gpu": False, "kernel_version": "flex_v1",
}

_ENVELOPE = {
    "challenge": _CHALLENGE_BLOCK,
    "total": 12,
    "leaders": [{"rank": 1, "username": "jo", "submission_id": 11,
                 "score": 0.7, "score_ci95": None,
                 "metrics": {"reward": 0.7}, "metrics_window": None,
                 "private_score": None, "private_metrics": None,
                 "is_my_submission": False, "can_open": True, "passed": True}],
    "me": {"rank": 4, "percentile": 66.7, "row": {}, "neighbors": []},
    "around": None,
    "matches": [{"rank": 1, "username": "jo"}],
    "course_context": {"course_id": 3, "pass_threshold": 0.5, "names_withheld": False},
}

# The same board as the backend serves it to a caller who is not a member of
# course 3: every key, the identity ones None.
_WITHHELD_ENVELOPE = {
    "challenge": _CHALLENGE_BLOCK,
    "total": 1,
    "leaders": [{"rank": 1, "username": None, "avatar_key": None,
                 "submission_id": None, "submission_name": None,
                 "score": 0.7, "score_ci95": None,
                 "metrics": {"reward": 0.7}, "metrics_window": None,
                 "private_score": None, "private_metrics": None,
                 "is_my_submission": False, "can_open": False,
                 "team_id": None, "team_name": None, "team_members": None,
                 "datagouv_reuse": None, "passed": True}],
    "me": None,
    "around": None,
    "matches": None,
    "course_context": {"course_id": 3, "pass_threshold": 0.5, "names_withheld": True},
}


def _has_pandas():
    try:
        import pandas  # noqa: F401
    except ImportError:
        return False
    return True


def test_leaderboard_sends_the_consoles_query_keys():
    """The console sends `aggregate`, `limit`, `window`, `me`, `q`; each is
    sent only when passed. One board per challenge: no `course_id` (4.23.0)."""
    c, rec = make_client(lambda m, p, k: (200, _ENVELOPE))
    c.leaderboard(4, top=10, aggregate="user", me=True, q="jo", window=5)
    assert rec.last["path"] == "/leaderboard/challenge/4"
    assert rec.last["params"] == {"limit": 10, "aggregate": "user",
                                  "window": 5, "me": "true", "q": "jo"}
    try:
        c.leaderboard(4, course_id=3)
    except TypeError:
        pass
    else:
        raise AssertionError("course_id= is gone")
    c.leaderboard(4)
    assert rec.last["params"] is None
    c.leaderboard(4, aggregate="user")
    assert rec.last["params"] == {"aggregate": "user"}
    c.leaderboard(4, top=2)
    assert rec.last["params"] == {"limit": 2}


def test_leaderboard_sends_board_when_passed():
    """`board` picks the public or the private board; left out, the server
    serves the final board (private evaluation, P6b)."""
    c, rec = make_client(lambda m, p, k: (200, _ENVELOPE))
    c.leaderboard(4, board="private")
    assert rec.last["params"] == {"board": "private"}
    c.leaderboard(4)
    assert rec.last["params"] is None


def test_private_metrics_become_private_metrics_columns():
    """A row's `private_metrics` is spread into one `private_metrics_<key>`
    column per declared key; a null `private_metrics` gives None."""
    row = _ENVELOPE["leaders"][0]
    envelope = {**_ENVELOPE, "leaders": [
        {**row, "private_score": 0.8, "private_metrics": {"reward": 0.8}},
        {**row, "private_score": None, "private_metrics": None},
    ]}
    shown, hidden = client_module._leaderboard_records(envelope)
    assert shown["private_metrics_reward"] == 0.8
    assert hidden["private_metrics_reward"] is None
    assert "private_metrics" not in shown


@pytest.mark.parametrize("keys", [("reward", "private_metrics_reward"),
                                  ("private_metrics_reward", "reward")])
def test_a_metric_key_named_like_a_private_column_is_refused(keys):
    """Whatever the declaration order: neither value silently replaces the other."""
    envelope = {**_ENVELOPE,
                "challenge": {**_ENVELOPE["challenge"], "metrics": [{"key": k} for k in keys]},
                "leaders": [{**_ENVELOPE["leaders"][0], "metrics": dict.fromkeys(keys, 0.25)}]}
    with pytest.raises(MLArenaError, match="private_metrics_reward"):
        client_module._leaderboard_records(envelope)


def test_submission_runs_sends_is_private_when_passed():
    c, rec = make_client()
    c.submission_runs(9, is_private=True)
    assert rec.last["params"]["is_private"] == "true"
    c.submission_runs(9)
    assert "is_private" not in rec.last["params"]


def test_leaderboard_is_one_shape_whatever_the_parameters():
    """The backend serves one envelope, with or without `limit`. With
    pandas the rows are `leaders` and every other block rides on `df.attrs`;
    without pandas the envelope comes back as served. Nothing depends on
    which parameters were passed."""
    c, _ = make_client(lambda *_: (200, _ENVELOPE))
    for kwargs in ({}, {"top": 10}, {"top": 10, "aggregate": "user"},
                   {"top": 10, "me": True},
                   {"q": "jo"}, {"window": 5}):
        out = c.leaderboard(4, **kwargs)
        if _has_pandas():
            assert out.to_dict("records") == [{
                "rank": 1, "username": "jo", "submission_id": 11,
                "score": 0.7, "score_ci95": None, "is_my_submission": False,
                "can_open": True, "passed": True, "reward": 0.7,
                "private_score": None, "private_metrics_reward": None,
            }], kwargs
            assert out.attrs == {
                **{k: v for k, v in _ENVELOPE.items() if k != "leaders"},
                "metrics": [_REWARD_SPEC],
            }
            assert out.attrs["metrics"][0]["order"] == "desc"
            assert out.attrs["me"]["rank"] == 4
        else:
            assert out == _ENVELOPE, kwargs


def test_leaderboard_with_names_withheld_keeps_every_column():
    """A course board read from outside the course: the rows as served, their
    identity columns present and empty, and the flag on `course_context`."""
    c, _ = make_client(lambda *_: (200, _WITHHELD_ENVELOPE))
    out = c.leaderboard(4)
    if _has_pandas():
        (row,) = out.to_dict("records")
        assert out.attrs["course_context"]["names_withheld"] is True
    else:
        (row,) = out["leaders"]
        assert out["course_context"]["names_withheld"] is True
    for key in ("username", "avatar_key", "submission_id", "submission_name",
                "team_id", "team_name", "team_members", "datagouv_reuse"):
        assert key in row and row[key] is None, key
    assert row["can_open"] is False
    assert row["rank"] == 1 and row["score"] == 0.7 and row["passed"] is True


def test_leaderboard_search_on_a_withheld_board_carries_the_refusal():
    reason = ("q and around are not available on a course leaderboard whose "
              "names are withheld: only the course's members may search it")
    c, _ = make_client(lambda *_: (400, {"error": reason}))
    for kwargs in ({"q": "jo"}, {"around": 11}):
        try:
            c.leaderboard(4, **kwargs)
        except MLArenaError as exc:
            assert exc.status_code == 400 and reason in str(exc)
        else:
            raise AssertionError("expected MLArenaError")


def test_leaderboard_without_course_context_attaches_none():
    plain = {k: v for k, v in _ENVELOPE.items() if k != "course_context"}
    c, _ = make_client(lambda *_: (200, plain))
    out = c.leaderboard(4)
    if _has_pandas():
        assert "course_context" not in out.attrs
    else:
        assert "course_context" not in out


def test_leaderboard_refused_query_carries_the_reply():
    c, _ = make_client(lambda *_: (400, {"error": "Invalid aggregate value. Must be 'user' or omitted."}))
    try:
        c.leaderboard(4, aggregate="team")
        raise AssertionError("expected MLArenaError")
    except mlarena.MLArenaError as exc:
        assert exc.status_code == 400
        assert exc.body["error"].startswith("Invalid aggregate value")


def test_challenge_admin_and_creator_routes():
    tags = [{"id": 1, "name": "rl"}]

    def router(method, path, kwargs):
        if path == "/challenge_tags/tags":
            return (200, tags)
        return (201, {"id": 4}) if method == "POST" else (200, {"id": 4})

    c, rec = make_client(router, scope="creator")
    c.update_settings(4, machine_id=2)
    assert (rec.last["method"], rec.last["path"]) == (
        "PUT", "/creator_challenge/challenge/4/settings")
    assert rec.last["json"] == {"machine_id": 2}
    c.machines(kernel_version="file_v1")
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/machines/")
    c.workspace()
    assert rec.last["path"] == "/author/workspace"
    c.list_tags()
    assert rec.last["path"] == "/challenge_tags/tags"

    c.set_challenge_tags(4, tag_ids=[1])
    assert rec.last["path"] == "/creator_challenge/challenge/4/tags"
    c.update_agent_template(4, "class Agent: ...")
    assert rec.last["path"] == "/creator_challenge/challenge/4/agent-template"
    assert rec.last["json"] == {"agent_template": "class Agent: ..."}
    c.start_challenge(4)
    assert rec.last["path"] == "/creator_challenge/challenge/4/start"


def test_update_settings_sends_the_metric_direction():
    """The direction is the ranking spec's `order`, sent inside `metrics` —
    every settings kwarg is the Evaluation column's own name."""
    asc = {**_REWARD_SPEC, "key": "rmse", "label": "RMSE", "order": "asc"}
    c, rec = make_client(scope="creator")
    c.update_settings(4, metrics=[asc],
                      episode_budget_brackets=[[0.5, 3], [0.1, 10]])
    assert rec.last["path"] == "/creator_challenge/challenge/4/settings"
    assert rec.last["json"] == {
        "metrics": [asc],
        "episode_budget_brackets": [[0.5, 3], [0.1, 10]],
    }


def test_update_settings_metric_order_is_a_type_error():
    """4.0.0 (D5): `metric_order=` is not an alias of anything; the error
    names `metrics`, the keyword that replaced it."""
    c, rec = make_client(scope="creator")
    try:
        c.update_settings(4, metric_order="asc")
    except TypeError as exc:
        assert "metrics=" in str(exc)
        assert rec.calls == []
    else:
        raise AssertionError("metric_order= was accepted")


# --------------------------------------------------------------------------- #
# 4.0.0: the leaderboard DataFrame spreads the declared metrics
# --------------------------------------------------------------------------- #

_CRPS_METRICS = [
    {"key": "crps", "label": "Mean CRPS", "source": "score", "agg": "mean",
     "order": "asc", "format": "number", "unit": "mm", "precision": 4,
     "is_ranking": True, "visible": True},
    {"key": "n_samples", "label": "Samples", "source": "env", "agg": "sum",
     "order": None, "format": "integer", "unit": None, "precision": 0,
     "is_ranking": False, "visible": True},
    {"key": "action_time_max", "label": "Max step time", "source": "platform",
     "agg": "max", "order": "asc", "format": "seconds", "unit": None,
     "precision": 3, "is_ranking": False, "visible": False},
]


def _board(window_days, leaders):
    return {
        "challenge": {"challenge_id": 9, "metrics": _CRPS_METRICS,
                      "window_days": window_days, "has_gpu": False},
        "total": len(leaders), "leaders": leaders, "me": None, "matches": [],
    }


def _leader(rank, score, metrics, window):
    return {"rank": rank, "username": f"u{rank}", "submission_id": 100 + rank,
            "score": score, "score_ci95": None, "metrics": metrics,
            "metrics_window": window, "private_score": None,
            "private_metrics": None, "number_of_runs": 3}


def test_leaderboard_dataframe_has_one_column_per_declared_key():
    if not _has_pandas():
        return
    board = _board(None, [
        _leader(1, 0.21, {"crps": 0.21, "n_samples": 40.0,
                          "action_time_max": 0.5}, None),
        _leader(2, None, None, None),  # no scored run yet
    ])
    c, _ = make_client(lambda *_: (200, board))
    df = c.leaderboard(9)
    assert "metrics" not in df.columns and "metrics_window" not in df.columns
    for key in ("score", "crps", "n_samples", "action_time_max"):
        assert key in df.columns, key
    assert not any(col.startswith("metrics_window_") for col in df.columns)
    assert df.loc[0, "crps"] == 0.21 and df.loc[0, "score"] == 0.21
    assert df.loc[0, "n_samples"] == 40.0
    assert df.loc[1, "crps"] is None or df["crps"].isna()[1]
    assert df.attrs["metrics"] == _CRPS_METRICS
    assert df.attrs["challenge"]["metrics"] == _CRPS_METRICS
    assert df.attrs["challenge"]["window_days"] is None


def test_leaderboard_dataframe_windowed_columns():
    if not _has_pandas():
        return
    board = _board(30, [
        _leader(1, 0.21, {"crps": 0.21, "n_samples": 40.0,
                          "action_time_max": 0.5},
                {"crps": 0.19, "n_samples": 12.0, "action_time_max": 0.4}),
        _leader(2, 0.30, {"crps": 0.30, "n_samples": 10.0,
                          "action_time_max": 0.2}, None),  # empty window
    ])
    c, _ = make_client(lambda *_: (200, board))
    df = c.leaderboard(9)
    for key in ("crps", "n_samples", "action_time_max"):
        assert f"metrics_window_{key}" in df.columns, key
    assert df.loc[0, "metrics_window_crps"] == 0.19
    assert df.loc[0, "metrics_window_n_samples"] == 12.0
    assert df["metrics_window_crps"].isna()[1]
    assert df.loc[1, "crps"] == 0.30


def test_leaderboard_row_missing_a_declared_key_fails_fast():
    """The backend serves every declared key; a row without one is drift and
    raises, instead of showing an empty cell."""
    if not _has_pandas():
        return
    board = _board(None, [_leader(1, 0.21, {"crps": 0.21}, None)])
    c, _ = make_client(lambda *_: (200, board))
    try:
        c.leaderboard(9)
    except KeyError as exc:
        assert "n_samples" in str(exc)
    else:
        raise AssertionError("a row missing a declared key was accepted")


_FOOTPRINT_SPECS = [
    {"key": "energy", "label": "Energy / run", "source": "platform", "agg": "mean",
     "order": "asc", "format": "energy", "unit": None, "precision": 2,
     "is_ranking": False, "visible": True},
    {"key": "co2e", "label": "CO₂e / run", "source": "platform", "agg": "mean",
     "order": "asc", "format": "mass", "unit": None, "precision": 2,
     "is_ranking": False, "visible": True},
]


def test_leaderboard_carries_the_footprint_columns():
    """4.15.0: a flex_v1 board declares `energy` / `co2e` (formats `energy` /
    `mass`): each is a plain column, None for a submission with no metered
    run, and `format_metric` reads it under its descriptor."""
    if not _has_pandas():
        return
    metrics = _CRPS_METRICS + _FOOTPRINT_SPECS
    board = {
        "challenge": {"challenge_id": 9, "metrics": metrics, "window_days": None,
                      "has_gpu": False},
        "total": 2, "me": None, "matches": [],
        "leaders": [
            _leader(1, 0.21, {"crps": 0.21, "n_samples": 40.0, "action_time_max": 0.5,
                              "energy": 0.0042, "co2e": 0.00021}, None),
            _leader(2, 0.30, {"crps": 0.30, "n_samples": 10.0, "action_time_max": 0.2,
                              "energy": None, "co2e": None}, None),
        ],
    }
    c, _ = make_client(lambda *_: (200, board))
    df = c.leaderboard(9)
    assert df.loc[0, "energy"] == 0.0042 and df.loc[0, "co2e"] == 0.00021
    assert df["energy"].isna()[1] and df["co2e"].isna()[1]
    specs = {d["key"]: d for d in df.attrs["metrics"]}
    assert mlarena.format_metric(df.loc[0, "energy"], specs["energy"]) == "4.20 mWh"
    assert mlarena.format_metric(df.loc[0, "co2e"], specs["co2e"]) == "0.21 mg"
    assert mlarena.format_metric(None, specs["energy"]) == "—"


def test_run_rows_keep_the_footprint_columns_as_served():
    """The per-run footprint is served under the backend's column names and
    returned untouched; an unmetered run's CPU time is None, not a float."""
    agent_row = {
        "id": 1, "submission_id": 5, "score": 1.0,
        "agent_metric_cpu_time_total_sec": None, "agent_metric_vram_max_bytes": None,
        "agent_busy_time_sec": 1.25, "agent_call_count": 200,
        "agent_call_time_total_sec": 0.75, "agent_metric_ram_gib_sec": None,
        "agent_metric_gpu_energy_j": None, "agent_metric_gpu_busy_sec": None,
        "agent_energy_wh": None, "agent_co2e_g": None,
    }
    run = {"simulation_result_id": 3, "env_metric_cpu_time_total_sec": None,
           "env_metric_ram_gib_sec": None, "env_metric_gpu_energy_j": None,
           "env_metric_gpu_busy_sec": None, "env_energy_wh": None, "env_co2e_g": None,
           "submission_results": [agent_row]}
    page = {"runs": [run], "total": 1, "challenge_context": {"metrics": []}}
    c, _ = make_client(lambda *_: (200, page))
    assert c.submission_runs(5) == page
    doc = MLArenaClient.submission_runs.__doc__
    for key in ("agent_busy_time_sec", "agent_call_count", "agent_call_time_total_sec",
                "agent_metric_ram_gib_sec", "agent_metric_gpu_energy_j",
                "agent_metric_gpu_busy_sec", "agent_energy_wh", "agent_co2e_g",
                "env_metric_ram_gib_sec", "env_metric_gpu_energy_j",
                "env_metric_gpu_busy_sec", "env_energy_wh", "env_co2e_g"):
        assert key in doc, key


def test_a_runs_credits_carry_what_it_used_as_served():
    """What a run was charged for: `cpu_time_sec` and `gpu_busy_sec` over its
    attempts, None (never 0) on a run nothing was measured of. The docstring
    names every key."""
    measured = {"amount": "9.4000", "seconds": 240.0, "cpu_time_sec": 192.0,
                "gpu_busy_sec": 24.0, "kind": "participant_run"}
    lost = {**measured, "amount": "4.0000", "cpu_time_sec": None, "gpu_busy_sec": None}
    page = {"runs": [{"simulation_result_id": 3, "credits": measured, "submission_results": []},
                     {"simulation_result_id": 4, "credits": lost, "submission_results": []}],
            "total": 2}
    c, _ = make_client(lambda *_: (200, page))
    for runs in (c.submission_runs(5)["runs"], c.creator_runs(7)["runs"]):
        assert [run["credits"] for run in runs] == [measured, lost]
    doc = MLArenaClient.submission_runs.__doc__
    credits_doc = doc[doc.index("`credits`"):doc.index("`job_retry_count`")]
    for key in measured:
        assert f"`{key}`" in credits_doc, key


def test_leaderboard_key_colliding_with_a_row_column_raises():
    if not _has_pandas():
        return
    spec = {**_REWARD_SPEC, "key": "username"}
    board = {
        "challenge": {"challenge_id": 9, "metrics": [spec],
                      "window_days": None, "has_gpu": False},
        "total": 1, "me": None, "matches": [],
        "leaders": [{"rank": 1, "username": "jo", "score": 1.0,
                     "metrics": {"username": 1.0}, "metrics_window": None,
                     "private_score": None, "private_metrics": None}],
    }
    c, _ = make_client(lambda *_: (200, board))
    try:
        c.leaderboard(9)
    except mlarena.MLArenaError as exc:
        assert "username" in str(exc)
    else:
        raise AssertionError("a colliding metric key overwrote a row column")


def test_leaderboard_without_pandas_keeps_the_metrics_dicts():
    """Without pandas the envelope is returned as served: `metrics` stays a
    dict on each row."""
    import builtins
    real_import = builtins.__import__

    def no_pandas(name, *args, **kwargs):
        if name == "pandas":
            raise ImportError("no pandas")
        return real_import(name, *args, **kwargs)

    board = _board(30, [_leader(1, 0.2, {"crps": 0.2, "n_samples": 1.0,
                                         "action_time_max": 0.1},
                                {"crps": 0.2, "n_samples": 1.0,
                                 "action_time_max": 0.1})])
    c, _ = make_client(lambda *_: (200, board))
    builtins.__import__ = no_pandas
    try:
        out = c.leaderboard(9)
    finally:
        builtins.__import__ = real_import
    assert out == board
    assert out["leaders"][0]["metrics"]["crps"] == 0.2


def test_update_settings_daily_deploy_limit_key():
    c, rec = make_client(scope="creator")
    c.update_settings(4, daily_deploy_limit=5)
    assert rec.last["path"] == "/creator_challenge/challenge/4/settings"
    assert rec.last["json"] == {"daily_deploy_limit": 5}


def test_update_settings_max_active_submissions_key():
    c, rec = make_client(scope="creator")
    c.update_settings(4, max_active_submissions_per_participant=3)
    assert rec.last["path"] == "/creator_challenge/challenge/4/settings"
    assert rec.last["json"] == {"max_active_submissions_per_participant": 3}


# --------------------------------------------------------------------------- #
# Python compat: old method names and keyword arguments
# --------------------------------------------------------------------------- #


def _call_warns(fn, *args, **kwargs):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = fn(*args, **kwargs)
    messages = [str(w.message) for w in caught
                if issubclass(w.category, DeprecationWarning)]
    return result, messages


def test_every_renamed_method_is_an_alias_of_a_real_method():
    for old, new in {**client_module._RENAMED_METHODS,
                     **client_module._KEYED_BY_SUBMISSION_METHODS}.items():
        alias = getattr(MLArenaClient, old)
        assert alias.__doc__ == f"Deprecated alias for :meth:`{new}`.", old
        target = getattr(MLArenaClient, new)
        assert not (target.__doc__ or "").startswith("Deprecated alias"), new
    # Kept names are real methods, not aliases.
    for kept in ("agent_runtime", "set_agent_runtime", "update_agent_template",
                 "submit", "status"):
        assert not (getattr(MLArenaClient, kept).__doc__ or "").startswith(
            "Deprecated alias"), kept


def test_old_submission_method_names_forward_to_new_wire():
    c, rec = make_client(lambda m, p, k: (201, {"submission_id": 11}) if m == "POST"
                         else (200, {"status": "ok"}))

    out, msgs = _call_warns(c.create_attached_agent, 4, agent_name="old",
                            copy_from_agent_id=9)
    assert out == {"submission_id": 11}
    assert rec.last["path"] == "/submissions/challenge/4"
    assert rec.last["json"] == {"submission_name": "old", "copy_from_submission_id": 9}
    assert any("create_attached_agent() is deprecated" in m for m in msgs), msgs
    assert any("agent_name= is deprecated, use submission_name=" in m for m in msgs), msgs
    assert any("copy_from_agent_id= is deprecated" in m for m in msgs), msgs

    _, msgs = _call_warns(c.agent_status, 4, attache_agent_id=11)
    assert rec.last["path"] == "/submissions/submission/11"
    assert any("agent_status() is deprecated, use .submission()" in m for m in msgs)
    assert any("attache_agent_id= is deprecated, use submission_id=" in m for m in msgs)

    _, msgs = _call_warns(c.agent_games, 11)
    assert rec.last["path"] == "/submissions/submission/11/runs"

    _, msgs = _call_warns(c.deploy_agent, 4, 11)
    assert rec.last["path"] == "/submissions/challenge/4/11/deploy"
    _, _ = _call_warns(c.agent_deploy_status, 4, 11)
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/challenge/4/11/deploy")
    _, _ = _call_warns(c.delete_agent, 4, 11)
    assert (rec.last["method"], rec.last["path"]) == ("DELETE", "/submissions/challenge/4/11")
    _, _ = _call_warns(c.list_agent_files, 4, 11)
    assert rec.last["path"] == "/submissions/challenge/4/11/file"
    _, _ = _call_warns(c.delete_agent_file, 4, 11, "a.py")
    assert rec.last["data"] == {"delete_file": "a.py"}

    # set_agent_runtime keeps its name; its old id keyword still works.
    _, msgs = _call_warns(c.set_agent_runtime, attache_agent_id=11, runtime_id=3)
    assert rec.last["path"] == "/submissions/agent_runtime/11"


def test_old_upload_names_and_status_agent_id():
    c, rec = make_client(lambda m, p, k: (200, {"content": "src"})
                         if p.endswith("/content") else (200, {"status": "ok"}))
    with tempfile.TemporaryDirectory() as d:
        _call_warns(c.upload_agent_file, 4, 11, _tmp_file(d, "agent.py"))
    assert rec.last["path"] == "/submissions/challenge/4/11/file"
    out, _ = _call_warns(c.get_agent_file_content, 4, 11, "agent.py")
    assert out == "src"
    _call_warns(c.update_agent_file_content, 4, 11, "agent.py", "x")
    assert rec.last["files"]["file"][0] == "agent.py"

    _, msgs = _call_warns(c.status, agent_id=5)
    assert rec.last["path"] == "/submissions/submission/5"
    assert any("agent_id= is deprecated, use submission_id=" in m for m in msgs), msgs


def test_old_submit_kwarg_and_both_spellings_rejected():
    c, rec = make_client(_submit_router())
    out, msgs = _call_warns(c.submit, 4, agent=MyAgent, agent_name="legacy")
    assert rec.calls[1]["json"] == {"submission_name": "legacy"}
    assert out == {"submission_id": 11, "deploy": {"message": "queued"}}
    assert any("agent_name= is deprecated" in m for m in msgs), msgs

    try:
        c.submit(4, agent=MyAgent, agent_name="a", submission_name="b")
        raise AssertionError("expected TypeError")
    except TypeError as exc:
        assert "pass only submission_name=" in str(exc)


def test_old_settings_kwarg_sends_new_key():
    c, rec = make_client(scope="creator")
    _, msgs = _call_warns(c.update_settings, 4, max_active_agents_per_participant=2)
    assert rec.last["json"] == {"max_active_submissions_per_participant": 2}
    assert any("max_active_agents_per_participant= is deprecated" in m for m in msgs)


def test_old_copy_kwarg_sends_new_key():
    """`create_competition` (gone in 4.27.0: an admin's) was the alias that
    passed it; `add_course_challenge` still takes the old spelling."""
    c, rec = make_client(lambda *_: (201, {"challenge_id": 9}), scope="author")
    _, msgs = _call_warns(c.add_course_challenge, 7, copy_from_competition_id=3)
    assert rec.last["json"]["copy_from_challenge_id"] == 3
    assert any("copy_from_competition_id= is deprecated" in m for m in msgs)


def test_challenge_rename_aliases_still_work():
    c, rec = make_client(lambda m, p, k: (200, {**_ENVELOPE, "leaders": []}
                                          if p.startswith("/leaderboard/")
                                          else {"items": [], "metadata": {}}),
                         scope="author")
    _, msgs = _call_warns(c.competitions)
    assert rec.last["path"] == "/challenges/"
    assert any("competitions() is deprecated" in m for m in msgs), msgs
    _call_warns(c.leaderboard, competition_id=43)
    assert rec.last["path"] == "/leaderboard/challenge/43"
    calls = len(rec.calls)
    try:
        c.attach_competition(2, competition_id=42)
    except MLArenaError as err:
        assert "create it with `add_course_challenge`" in str(err)
    else:
        raise AssertionError("attach_competition is gone")
    assert len(rec.calls) == calls
    _call_warns(c.reorder_module_competitions, 2, ordered_competition_ids=[3, 1])
    assert rec.last["path"] == "/teacher/modules/2/challenges/reorder"
    assert CompetitionNotFoundError is ChallengeNotFoundError


# Every deprecated method name, called the way it could be called in the last
# release that defined it: each parameter by its old keyword (the signatures
# are the ones in this repository's history). `_FILE` stands for a path on
# disk. Beside it, the same request made through the method that replaced it.
_FILE = object()

_OLD_KEYWORD_CALLS = {
    "competitions": (
        {"q": "maze", "tags": ["rl"], "status": "started", "page": 2, "per_page": 5},
        lambda c, f: c.challenges(q="maze", tags=["rl"], status="started", page=2, per_page=5),
    ),
    "competition": (
        {"competition_id": 4},
        lambda c, f: c.challenge(4),
    ),
    "creator_competitions": (
        {},
        lambda c, f: c.creator_challenges(),
    ),
    "set_competition_tags": (
        {"competition_id": 4, "tag_names": ["rl"]},
        lambda c, f: c.set_challenge_tags(4, ["rl"]),
    ),
    "update_competition": (
        {"competition_id": 4, "name": "N", "description": "d", "is_award_points": True},
        lambda c, f: c.update_challenge(4, name="N", description="d", is_award_points=True),
    ),
    "set_competition_image": (
        {"competition_id": 4, "image_path": _FILE},
        lambda c, f: c.set_challenge_image(4, f),
    ),
    "set_competition_markdown": (
        {"competition_id": 4, "content": "# hi"},
        lambda c, f: c.set_challenge_markdown(4, "# hi"),
    ),
    "start_competition": (
        {"competition_id": 4},
        lambda c, f: c.start_challenge(4),
    ),
    "stop_competition": (
        {"competition_id": 4},
        lambda c, f: c.stop_challenge(4),
    ),
    "update_competition_link": (
        {"module_id": 2, "competition_id": 42, "pass_threshold": 50.0},
        lambda c, f: c.update_course_challenge(2, 42, pass_threshold=50.0),
    ),
    "reorder_module_competitions": (
        {"module_id": 2, "ordered_competition_ids": [3, 1]},
        lambda c, f: c.reorder_module_challenges(2, [3, 1]),
    ),
    "create_attached_agent": (
        {"competition_id": 4, "agent_name": "old", "copy_from_agent_id": 9},
        lambda c, f: c.create_submission(4, "old", 9),
    ),
    "upload_agent_file": (
        {"competition_id": 4, "attache_agent_id": 11, "file_path": _FILE},
        lambda c, f: c.upload_submission_file(4, 11, f),
    ),
    "deploy_agent": (
        {"competition_id": 4, "attache_agent_id": 11},
        lambda c, f: c.deploy_submission(4, 11),
    ),
    "agent_deploy_status": (
        {"competition_id": 4, "attache_agent_id": 11},
        lambda c, f: c.submission_deploy_status(4, 11),
    ),
    "delete_agent": (
        {"competition_id": 4, "attache_agent_id": 11},
        lambda c, f: c.delete_submission(4, 11),
    ),
    "list_agent_files": (
        {"competition_id": 4, "attache_agent_id": 11},
        lambda c, f: c.list_submission_files(4, 11),
    ),
    "get_agent_file_content": (
        {"competition_id": 4, "attache_agent_id": 11, "filename": "agent.py"},
        lambda c, f: c.get_submission_file_content(4, 11, "agent.py"),
    ),
    "update_agent_file_content": (
        {"competition_id": 4, "attache_agent_id": 11, "filename": "agent.py", "content": "x"},
        lambda c, f: c.update_submission_file_content(4, 11, "agent.py", "x"),
    ),
    "delete_agent_file": (
        {"competition_id": 4, "attache_agent_id": 11, "filename": "agent.py"},
        lambda c, f: c.delete_submission_file(4, 11, "agent.py"),
    ),
    "agent_games": (
        {"attache_agent_id": 11},
        lambda c, f: c.submission_runs(11),
    ),
    "submission_games": (
        {"submission_id": 11},
        lambda c, f: c.submission_runs(11),
    ),
    "csv_ground_truth": (
        {"challenge_id": 4},
        lambda c, f: c.submission_layout(4),
    ),
    # These three took the challenge id first; `submission()` takes the
    # submission alone.
    "agent_status": (
        {"competition_id": 4, "attache_agent_id": 11},
        lambda c, f: c.submission(11),
    ),
    "submission_status": (
        {"challenge_id": 4, "submission_id": 11},
        lambda c, f: c.submission(11),
    ),
    "submission_overview": (
        {"challenge_id": 4, "submission_id": 11},
        lambda c, f: c.submission(11),
    ),
}


def _alias_router(method, path, kwargs):
    """A reply every method above accepts."""
    if path == "/challenge_tags/tags":
        return 200, [{"id": 7, "name": "rl"}]
    if method == "POST" and re.fullmatch(r"/submissions/challenge/\d+", path):
        return 201, {"submission_id": 11}
    return 200, {"items": [], "metadata": {}, "challenges": [], "courses": [],
                 "content": "src", "runs": []}


def _sent(rec):
    """What each recorded request sent, without the transport's own keys; an
    uploaded file by its name and its bytes, or the path it was read from
    when it was a handle on disk (closed by now)."""
    def content(body):
        if hasattr(body, "getvalue"):
            return body.getvalue()
        return body.name if hasattr(body, "read") else body

    sent = []
    for call in rec.calls:
        files = {
            field: (name, content(body))
            for field, (name, body, *_) in (call.get("files") or {}).items()
        }
        sent.append({
            "method": call["method"], "path": call["path"],
            "json": call.get("json"), "params": call.get("params"),
            "data": call.get("data"), "files": files,
        })
    return sent


def test_the_old_keyword_call_of_every_alias_is_listed():
    assert set(_OLD_KEYWORD_CALLS) == (
        set(client_module._RENAMED_METHODS)
        | set(client_module._KEYED_BY_SUBMISSION_METHODS)
    )
    # ... and every old keyword of the compat map is passed by one of them or
    # by a method that kept its name (tested above).
    passed = {name for kwargs, _ in _OLD_KEYWORD_CALLS.values() for name in kwargs}
    assert set(client_module._LEGACY_KWARGS) - passed == {
        "agent_id",                           # status(agent_id=)
        "max_active_agents_per_participant",  # update_settings(...)
        "copy_from_competition_id",           # add_course_challenge(...)
    }


@pytest.mark.parametrize("old_name", sorted(_OLD_KEYWORD_CALLS))
def test_an_alias_called_with_its_old_keywords_reaches_the_new_method(old_name, tmp_path):
    """A frozen alias keeps accepting what its method accepted: every
    parameter by keyword, under its old name. `update_competition_link`
    raised a bare TypeError on such a call, its replacement taking the two
    ids by position only."""
    path = str(tmp_path / "agent.py")
    with open(path, "wb") as fh:
        fh.write(b"x = 1\n")
    old_kwargs, new_call = _OLD_KEYWORD_CALLS[old_name]
    old_kwargs = {key: path if value is _FILE else value for key, value in old_kwargs.items()}

    c, expected = make_client(_alias_router, scope="author")
    with warnings.catch_warnings():
        # `creator_challenges` is itself deprecated.
        warnings.simplefilter("ignore", DeprecationWarning)
        new_call(c, path)
    assert expected.calls, old_name

    c, rec = make_client(_alias_router, scope="author")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        getattr(c, old_name)(**old_kwargs)
    assert _sent(rec) == _sent(expected)

    deprecations = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    assert any(f"{old_name}() is deprecated" in str(w.message) for w in deprecations)
    # Each warning names the caller's line, where the default filter shows it.
    assert {w.filename for w in deprecations
            if "is deprecated, use" in str(w.message)
            and ("= is deprecated" in str(w.message) or old_name in str(w.message))} == {__file__}


def test_update_competition_link_keeps_its_old_signature():
    """`(module_id, competition_id, **fields)`: both ids by position or by
    keyword. `module_id=` is the path's module, as it always was for this
    name (on `update_course_challenge` the keyword is the module to move to)."""
    c, rec = make_client(lambda *_: (200, {"challenge_id": 42}), scope="author")
    for args, kwargs in (
        ((2, 42), {}),
        ((2,), {"competition_id": 42}),
        ((2,), {"challenge_id": 42}),
        ((), {"module_id": 2, "competition_id": 42}),
        ((), {"competition_id": 42, "module_id": 2}),
    ):
        _call_warns(c.update_competition_link, *args, pass_threshold=None, **kwargs)
        assert rec.last["path"] == "/teacher/modules/2/challenges/42", (args, kwargs)
        assert rec.last["json"] == {"pass_threshold": None}, (args, kwargs)

    calls = len(rec.calls)
    with pytest.raises(TypeError, match="multiple values for argument 'module_id'"):
        _call_warns(c.update_competition_link, 2, 42, module_id=5)
    with pytest.raises(TypeError, match="missing required argument: 'challenge_id'"):
        _call_warns(c.update_competition_link, 2, pass_threshold=1.0)
    with pytest.raises(TypeError, match="got both competition_id= and challenge_id="):
        _call_warns(c.update_competition_link, 2, competition_id=42, challenge_id=42)
    # A field the route no longer has is refused by the method, by name.
    with pytest.raises(MLArenaError, match="unknown field"):
        _call_warns(c.update_competition_link, 2, 42, label="Final")
    assert len(rec.calls) == calls


def test_an_alias_that_dropped_the_challenge_id_names_it_when_missing():
    c, rec = make_client()
    with pytest.raises(TypeError, match="missing required argument: 'challenge_id'"):
        _call_warns(c.agent_status, attache_agent_id=11)
    assert rec.calls == []


def test_the_gone_aliases_raise_their_sentence_on_any_old_call():
    c, rec = make_client(scope="author")
    for name, kwargs in (
        ("attach_competition", {"module_id": 2, "competition_id": 42, "label": "Final",
                                "position": 0, "pass_threshold": 50.0}),
        ("detach_competition", {"module_id": 2, "competition_id": 42}),
    ):
        with pytest.raises(MLArenaError, match="create it with `add_course_challenge`"):
            getattr(c, name)(**kwargs)
    assert rec.calls == []


# --------------------------------------------------------------------------- #
# Hard cut: the client source only speaks the new wire
# --------------------------------------------------------------------------- #


def test_client_source_has_no_old_route_or_payload_key():
    with open(os.path.join(SDK_ROOT, "mlarena", "client.py"), encoding="utf-8") as fh:
        src = fh.read()
    for old in ("direct_attache_agents", "creator_competition", "competition_tags",
                "/competitions/", "/leaderboard/competition", "/attaches/",
                "agent_attached_result", '"attache_agent_id"', '"copy_from_agent_id"',
                '"max_active_agents_per_participant"'):
        # Old names may only appear as keys of the compat maps.
        hits = [line for line in src.splitlines()
                if old in line and not re.match(r'\s*"[a-z_]+": "[a-z_]+",$', line)]
        assert hits == [], (old, hits)


def test_the_two_version_strings_agree():
    """`pyproject.toml` is what the wheel is built and published under;
    `__version__` is what the installed package reports. A bump that touches
    only one of them ships a wheel whose metadata and runtime disagree, which
    is invisible until someone reads `mlarena.__version__` to check what they
    have. Asserting they match, rather than pinning a literal, keeps the guard
    without making every release edit this file."""
    with open(os.path.join(SDK_ROOT, "pyproject.toml"), encoding="utf-8") as fh:
        assert f'version = "{mlarena.__version__}"' in fh.read()


# --------------------------------------------------------------------------- #
# The read / monitor surface: one error contract, one exception per resource,
# and the routes the console had to itself.
# --------------------------------------------------------------------------- #


def test_a_missing_submission_is_a_submission_not_found_error():
    """A 404 on a submission used to raise `ChallengeNotFoundError`."""
    c, _ = make_client(lambda *_: (404, {"error": "Submission not found"}))

    for call in (
        lambda: c.submission(11),
        lambda: c.submission_runs(11),
        lambda: c.submission_deploys(11),
        lambda: c.update_submission(11, submission_name="v2"),
        lambda: c.submission_deploy_status(4, 11),
        lambda: c.delete_submission(4, 11),
        lambda: c.set_submission_visibility(11, True),
    ):
        try:
            call()
            raise AssertionError("expected SubmissionNotFoundError")
        except SubmissionNotFoundError as exc:
            # The server's reason, not "Not found".
            assert str(exc) == "Submission not found", str(exc)
        # `NotFoundError` is the catch-all for "it is not there".
        assert issubclass(SubmissionNotFoundError, NotFoundError)
        assert issubclass(ChallengeNotFoundError, NotFoundError)


def test_a_403_is_a_permission_denied_that_carries_the_reason():
    """It raised `AuthenticationError("Access denied")` — the wrong name, and
    the server's reason dropped. `PermissionDeniedError` still *is* an
    `AuthenticationError`, so existing `except` clauses keep working."""
    c, _ = make_client(lambda *_: (403, {"error": "You may not deploy this"}))
    try:
        c.deploy_submission(4, 11)
        raise AssertionError("expected PermissionDeniedError")
    except PermissionDeniedError as exc:
        assert str(exc) == "You may not deploy this"
        assert isinstance(exc, AuthenticationError)


def test_a_failed_deploy_status_keeps_the_servers_reason():
    """It ended on `raise_for_status()`, which threw the body away."""
    c, _ = make_client(lambda *_: (500, {"error": "the machine is down"}))
    try:
        c.submission_deploy_status(4, 11)
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert "the machine is down" in str(exc)
        assert exc.status_code == 500
        assert exc.body == {"error": "the machine is down"}


def test_a_refused_deploy_carries_the_servers_limits():
    """A deploy 409 body is `{"error", "deployment_limits",
    "active_submission_limits"}` — the blocks `submission_deploy_status()`
    returns. The message is unchanged; the body is on the exception."""
    c, _ = make_client(lambda *_: (409, _DEPLOY_409))
    try:
        c.deploy_submission(4, 11)
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert str(exc) == "deploy_submission failed: Daily deployment limit (5) reached"
        assert exc.submission_id is None  # set by submit() only
        assert exc.status_code == 409
        assert exc.body["deployment_limits"]["next_deploy_available_at"] == "2026-09-23T00:00:00+00:00"
        assert exc.body["active_submission_limits"]["max_active_submissions"] == 3
        assert isinstance(exc, mlarena.MLArenaError)


_NO_CREDITS_409 = {
    "error": ("No credits left for this challenge: your free credits are used up "
              "and you have no credits of your own."),
    "deployment_limits": {**_DEPLOY_409["deployment_limits"], "daily_deploys_used": 1,
                          "daily_deploys_remaining": 4, "can_deploy": True},
    "active_submission_limits": _DEPLOY_409["active_submission_limits"],
    "participant_credits": {"free_credits": "500.0000", "free_credits_used": "500.0000",
                            "free_credits_left": "0.0000", "own_balance": "0.0000",
                            "can_spend": False, "can_buy_credits": False},
}


@pytest.mark.parametrize("call", [
    lambda c: c.deploy_submission(4, 11),
    lambda c: c.add_match(4, 11, [12]),
])
def test_a_refusal_for_credits_says_what_the_participant_has_left(call):
    """An open challenge refuses a deploy and an added match with one body."""
    c, _ = make_client(lambda *_: (409, _NO_CREDITS_409))
    with pytest.raises(SubmissionError) as info:
        call(c)
    assert _NO_CREDITS_409["error"] in str(info.value)
    assert info.value.status_code == 409
    assert info.value.body["participant_credits"] == _NO_CREDITS_409["participant_credits"]


def test_what_a_participant_has_to_spend_is_read_as_served():
    credits = _NO_CREDITS_409["participant_credits"]
    c, _ = make_client(lambda *_: (200, {"participant_credits": credits}))
    assert c.submission_deploy_status(4, 11)["participant_credits"] == credits
    c, _ = make_client(lambda *_: (200, {"id": 4, "my_credits": credits}))
    assert c.challenge(4)["my_credits"] == credits


def test_every_http_refusal_carries_status_code_and_body():
    """401 / 403 / 404 / other: the same two attributes, the same messages."""
    for code, cls, message in (
        (401, AuthenticationError, "Invalid or missing API credentials."),
        (403, PermissionDeniedError, "Access denied"),
        (404, SubmissionNotFoundError, "Not found"),
        (500, SubmissionError, "submission failed: request failed"),
    ):
        c, _ = make_client(lambda *_, code=code: (code, {}))
        try:
            c.submission(11)
            raise AssertionError(f"expected {cls.__name__}")
        except cls as exc:
            assert str(exc) == message, (code, str(exc))
            assert exc.status_code == code
            assert exc.body == {}

    # A reply with no JSON object: the text is the message, `body` is None.
    class NoJson(FakeResponse):
        def json(self):
            raise ValueError("no json")
    c, _ = make_client()
    c._request = lambda *a, **k: NoJson(502)
    try:
        c.submission(11)
        raise AssertionError("expected SubmissionError")
    except SubmissionError as exc:
        assert exc.status_code == 502
        assert exc.body is None

    # Not raised for a reply at all: both attributes default to None, and the
    # positional message still works.
    local = SubmissionError("Provide exactly one of agent= or files=")
    assert (local.status_code, local.body) == (None, None)
    assert str(local) == "Provide exactly one of agent= or files="


def test_exception_classes_follow_their_section():
    """The runtime methods raised `MLArenaError` while every other submission
    method raises `SubmissionError`; `replays` (a challenge read) raised
    `SubmissionError`. `SubmissionError` is an `MLArenaError`, so `except
    MLArenaError` around the runtime calls keeps working. `runtime_options`
    is a read of the challenge (4.6.0), so it raises the challenge's
    error."""
    c, _ = make_client(lambda *_: (500, {"error": "down"}))
    for call in (lambda: c.agent_runtime(11),
                 lambda: c.set_agent_runtime(11, 7)):
        try:
            call()
            raise AssertionError("expected SubmissionError")
        except SubmissionError as exc:
            assert exc.status_code == 500
    try:
        c.replays(4)
        raise AssertionError("expected MLArenaError")
    except SubmissionError:
        raise AssertionError("replays is a challenge read, not a submission error")
    except mlarena.MLArenaError as exc:
        assert str(exc) == "replays failed: down"
    try:
        c.runtime_options(4)
        raise AssertionError("expected MLArenaError")
    except SubmissionError:
        raise AssertionError("runtime_options is a challenge read")
    except mlarena.MLArenaError as exc:
        assert str(exc) == "challenge failed: down"


def test_create_submission_404_names_the_id_that_is_wrong():
    """`copy_from_submission_id` pointing at a missing (or someone else's)
    submission answers 404 "Source submission not found"; it read as a
    missing *challenge*."""
    c, _ = make_client(lambda *_: (404, {"error": "Source submission not found"}))
    try:
        c.create_submission(4, "copy", copy_from_submission_id=99)
        raise AssertionError("expected SubmissionNotFoundError")
    except SubmissionNotFoundError as exc:
        assert str(exc) == "Source submission not found"
        assert exc.status_code == 404
    c, _ = make_client(lambda *_: (404, {"error": "Challenge not found"}))
    try:
        c.create_submission(4, "plain")
        raise AssertionError("expected ChallengeNotFoundError")
    except ChallengeNotFoundError as exc:
        assert str(exc) == "Challenge not found"


def test_to_dataframe_passes_a_dict_through():
    """The `{columns, data}` branch is gone: no route ever produced it."""
    env = {"total": 1, "leaders": [{"rank": 1}]}
    assert client_module._to_dataframe(env) is env
    assert "columns" not in client_module._to_dataframe.__code__.co_consts


def test_my_submissions_route_and_shape():
    c, rec = make_client(lambda *_: (200, {
        "submissions": [{"id": 11, "challenge_id": 4}],
        "started_submissions_count": 1,
        "course_cells": [],
    }))

    out = c.my_submissions()

    assert rec.last["method"] == "GET"
    assert rec.last["path"] == "/submissions/mine"
    assert rec.last["params"] == {}
    assert set(out) == {"submissions", "started_submissions_count", "course_cells"}

    c.my_submissions(challenge_id=4)
    assert rec.last["params"] == {"challenge_id": 4}


def test_old_submission_reads_forward_to_the_submission():
    """`submission_status(cid, sid)` and `submission_overview(cid, sid)` read
    the one submission route (4.6.0): the challenge id is dropped, the reply
    is the `submission()` shape. `submission_games(sid)` is `submission_runs`."""
    c, rec = make_client(lambda *_: (200, {"id": 11, "viewer_role": "owner"}))

    for old in ("submission_status", "submission_overview"):
        out, msgs = _call_warns(getattr(c, old), 4, 11)
        assert out == {"id": 11, "viewer_role": "owner"}
        assert (rec.last["method"], rec.last["path"]) == ("GET", "/submissions/submission/11")
        assert any(f"{old}() is deprecated, use .submission()" in m for m in msgs), msgs
    _call_warns(c.submission_status, challenge_id=4, submission_id=11)
    assert rec.last["path"] == "/submissions/submission/11"
    _call_warns(c.submission_overview, competition_id=4, submission_id=11)
    assert rec.last["path"] == "/submissions/submission/11"

    _, msgs = _call_warns(c.submission_games, 11)
    assert rec.last["path"] == "/submissions/submission/11/runs"
    assert any("submission_games() is deprecated, use .submission_runs()" in m
               for m in msgs), msgs


def test_leaderboard_sends_around_only_when_passed():
    c, rec = make_client(lambda *_: (200, {**_ENVELOPE, "leaders": []}))
    c.leaderboard(4)
    assert "around" not in (rec.last["params"] or {})
    c.leaderboard(4, around=11)
    assert rec.last["params"] == {"around": 11}


def test_the_client_reads_no_retired_payload_key():
    """The keys this surface renamed. They are gone from the server, so a
    `.get()` left behind here would silently read None forever.

    Only *quoted* occurrences count: the docstrings name the old spellings on
    purpose, in backticks, so a reader upgrading knows what moved.
    """
    with open(os.path.join(SDK_ROOT, "mlarena", "client.py"), encoding="utf-8") as fh:
        src = fh.read()
    for old in ("position_in_queue", "steps_completed", "current_reward",
                "deploymentLimits", "latestDeploy", "creation_date",
                "daily_deploys_count", "isEloRanked", "latest_error",
                "submission_performance",
                # 3.0: the flat 2.x run and the PascalCase leaderboard row
                # (its `error_type` is not listed: 4.1.0's chat turn view
                # serves a key of that name, read by `_wait_for_chat_turn`)
                "opponents", "number_agent", "summary_status",
                "Rank", "Username", "SubmissionName", "MeanReward",
                "IsMySubmission", "submissionId", "RankedOrder",
                "IsEloRanked", "PassThreshold", "Passed", "ranked_by",
                # 4.0: the score model (the six removed update_settings
                # keywords are quoted on purpose, to refuse them)
                "mean_reward", "mean_reward2", "reward_ci95", "ranked_order",
                "mean_metrics_detail", "mean_reward_30d", "is_continuous",
                # the overview's renamed error pair (the run's column names)
                "last_error_type", "last_error_message",
                # 4.2: the per-run columns (R5)
                "submission_reward", "submission_reward2",
                "submission_reward_variance", "submission_reward_n_episodes",
                "metrics_detail"):
        for literal in (f'"{old}"', f"'{old}'"):
            assert literal not in src, literal


# --------------------------------------------------------------------------- #
# 3.0: every read sends the bearer token, every refusal is an SDK exception
# --------------------------------------------------------------------------- #


def _every_read(c):
    """One call per method that used to skip the token or end on
    `requests`' `raise_for_status()` (the tag resolution behind
    `set_challenge_tags(tag_names=…)` included)."""
    return [
        lambda: c.challenges(),
        lambda: c.challenges(page=1),
        lambda: c.challenge(4),
        lambda: c.list_tags(),
        lambda: c.set_challenge_tags(4, tag_names=["rl"]),
        lambda: c.benchmark_status(4),
        lambda: c.global_ranking(),
        lambda: c.user_global_rank(7),
    ]


def test_every_read_sends_the_bearer_token():
    """`user_global_rank` is login-required and was sent without the token,
    so it answered 401 for everyone. `list_tags` and `global_ranking` are
    public, but a public route answers differently to
    a caller it can identify, and PROCESS.md promises the token on every
    read."""
    def router(method, path, kwargs):
        if path == "/challenge_tags/tags":
            return (200, [{"id": 1, "name": "rl"}])
        if path == "/ranking/":
            return (200, {"rankings": [], "metadata": {"total_users": 0}})
        return (200, {"ok": True})

    c, rec = make_client(router, scope="creator")
    for call in _every_read(c):
        rec.calls.clear()
        call()
        assert rec.calls
        for made in rec.calls:
            auth = (made.get("headers") or {}).get("Authorization", "")
            assert auth.startswith("Bearer "), made["path"]


def test_no_api_call_ends_on_raise_for_status():
    """A 5xx used to surface as `requests.HTTPError` with the server's
    reason thrown away, and a 401 on the routes that never called
    `_handle_response` was an `HTTPError` too. Every API refusal is an SDK
    exception carrying the reply. (`FakeResponse.raise_for_status` raises
    `AssertionError`, so a leftover call fails this test on its own.)"""
    c, _ = make_client(lambda *_: (500, {"error": "boom"}), scope="creator")
    for call in _every_read(c):
        try:
            call()
            raise AssertionError("expected MLArenaError")
        except mlarena.MLArenaError as exc:
            assert (exc.status_code, exc.body) == (500, {"error": "boom"})

    c, _ = make_client(lambda *_: (401, {"error": "nope"}), scope="creator")
    for call in _every_read(c):
        try:
            call()
            raise AssertionError("expected AuthenticationError")
        except mlarena.AuthenticationError as exc:
            assert (exc.status_code, exc.body) == (401, {"error": "nope"})

    # The one `.raise_for_status()` left is the presigned-R2 dataset download
    # in `download_dataset`: an R2 reply, not an API one (no `error` body).
    with open(os.path.join(SDK_ROOT, "mlarena", "client.py"), encoding="utf-8") as fh:
        assert fh.read().count(".raise_for_status()") == 1


def test_challenge_by_slug_gets_the_slug_route():
    detail = {"id": 8, "name": "1 Minute Permuted MNIST", "slug": "1-minute-permuted-mnist"}
    c, rec = make_client(lambda *_: (200, detail))
    assert c.challenge_by_slug("1-minute-permuted-mnist") == detail
    assert rec.last["method"] == "GET"
    assert rec.last["path"] == "/challenges/slug/1-minute-permuted-mnist"


def test_challenge_by_slug_raises_on_404():
    c, _ = make_client(lambda *_: (404, {"error": "Not found"}))
    with pytest.raises(ChallengeNotFoundError):
        c.challenge_by_slug("no-such-board")


# --------------------------------------------------------------------------- #
# Added matches (4.34.0)
# --------------------------------------------------------------------------- #

ADDED_RUN = {"simulation_result_id": 51, "job_status": "pending",
             "added_by": "participant", "submission_results": []}


def test_add_match_posts_the_opponents_and_returns_the_queued_run():
    c, rec = make_client(lambda *_: (201, ADDED_RUN))
    assert c.add_match(4, 11, [12, 13]) == ADDED_RUN
    assert (rec.last["method"], rec.last["path"]) == ("POST", "/submissions/challenge/4/11/runs")
    assert rec.last["json"] == {"opponent_ids": [12, 13]}


def test_add_match_refusals_keep_the_servers_sentence():
    sentence = "Daily deployment limit (2) reached: an added match uses one deploy."
    c, _ = make_client(lambda *_: (409, {"error": sentence}))
    with pytest.raises(SubmissionError) as info:
        c.add_match(4, 11, [12])
    assert info.value.status_code == 409
    assert sentence in str(info.value)
    assert "add_match failed" in str(info.value)

    c, _ = make_client(lambda *_: (404, {"error": "Submission not found"}))
    with pytest.raises(SubmissionNotFoundError):
        c.add_match(4, 11, [12])


def test_submission_deploy_status_serves_can_add_match_as_given():
    info = {"deployment_limits": {"can_deploy": True},
            "active_submission_limits": {}, "can_add_match": False}
    c, _ = make_client(lambda *_: (200, info))
    assert c.submission_deploy_status(4, 11)["can_add_match"] is False
