"""SDK tests for the creator-challenge methods the console had and the SDK did
not: the authoring reads (challenge detail, env / benchmark files, markdown,
image, tags, runs, submissions, assistants, kinds), the deletes, and the
clean-redeploy actions — plus the payload keys the settings write sends and
the machine list.

Same offline harness as ``test_teacher_admin.py``: the client's single HTTP
chokepoint (``MLArenaClient._request``) is replaced by a recorder, so each test
asserts the method → (verb, path, body, params) mapping the parity rule
requires without a network or a backend.

Runs under pytest *or* directly: ``python tests/test_creator.py``.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import mlarena
from mlarena.exceptions import MLArenaError


class FakeResponse:
    def __init__(self, status_code=200, json_data=None, text="", content=b""):
        self.status_code = status_code
        self._json = {} if json_data is None else json_data
        self.text = text
        self._content = content

    def json(self):
        return self._json

    def iter_content(self, chunk_size=1):
        yield self._content


class Recorder:
    def __init__(self, router=None):
        self.calls = []
        self.router = router

    def __call__(self, method, url, **kwargs):
        path = url.split("/api", 1)[1]
        self.calls.append({"method": method, "path": path, "url": url, **kwargs})
        if self.router is not None:
            result = self.router(method, path, kwargs)
            if result is not None:
                if isinstance(result, FakeResponse):
                    return result
                status, data = result
                return FakeResponse(status, data)
        return FakeResponse(200, {"ok": True})

    @property
    def last(self):
        return self.calls[-1]


def make_client(router=None, scope="author"):
    client = mlarena.connect(
        api_key=f"mlk_{scope}_abcd1234_deadbeef0000",
        base_url="https://example.com",
    )
    rec = Recorder(router)
    client._request = rec
    return client, rec


def _expect(cond, msg):
    if not cond:
        raise AssertionError(msg)


CREATOR = "/creator_challenge/challenge/7"


def _spec(key, label, source, agg, order, fmt, unit, precision, is_ranking,
          visible=True):
    return {"key": key, "label": label, "source": source, "agg": agg,
            "order": order, "format": fmt, "unit": unit,
            "precision": precision, "is_ranking": is_ranking,
            "visible": visible}


# docs/score_model.md §4.1 declarations (U1, U2 and an asc board).
REWARD_SPEC = _spec("reward", "Reward", "score", "mean", "desc", "number",
                    None, 2, True)
RMSE_SPEC = _spec("rmse", "RMSE", "score", "mean", "asc", "number", None, 3,
                  True)
RATED_METRICS = [
    _spec("elo", "Rating", "platform", "rating", "desc", "integer", None, 0,
          True),
    _spec("reward", "Reward", "score", "mean", "desc", "number", None, 2,
          False),
]


# --------------------------------------------------------------------------- #
# Reads: every creator GET the console had
# --------------------------------------------------------------------------- #

READS = [
    ("creator_challenge", (7,), CREATOR),
    ("list_env_files", (7,), CREATOR + "/env/files"),
    ("list_benchmark_files", (7,), CREATOR + "/benchmark/files"),
    ("challenge_markdown", (7,), CREATOR + "/markdown"),
    ("challenge_tags", (7,), CREATOR + "/tags"),
    ("creator_runs", (7,), CREATOR + "/runs"),
    ("creator_submissions", (7,), CREATOR + "/submissions"),
    ("challenge_assistants", (7,), CREATOR + "/assistants"),
    ("submission_layout", (7,), CREATOR + "/submission-layout"),
    ("scoring_form", (7,), CREATOR + "/scoring-form"),
    ("agent_template", (7,), CREATOR + "/agent-template"),
    ("challenge_overview", (7,), CREATOR + "/overview"),
    ("challenge_deploy_failures", (7,), CREATOR + "/deploy-failures"),
    ("challenge_participants", (7,), CREATOR + "/participants"),
    ("available_kinds", (), "/creator_challenge/available_kinds"),
]


def test_creator_runs_pages_with_offset_and_limit():
    """`creator_runs` sends the route's paging names; the default is the
    first page of 30."""
    c, rec = make_client(lambda *_: (200, {"runs": [], "total": 0, "offset": 0, "limit": 30}))
    c.creator_runs(7)
    _expect(rec.last["params"] == {"offset": 0, "limit": 30}, rec.last["params"])
    c.creator_runs(7, offset=30, limit=100)
    _expect(rec.last["path"] == CREATOR + "/runs", rec.last["path"])
    _expect(rec.last["params"] == {"offset": 30, "limit": 100}, rec.last["params"])


def test_creator_submissions_takes_no_course_filter():
    """A course challenge's submissions are its class's: no `course_id`."""
    c, rec = make_client(lambda *_: (200, {"submissions": [], "metrics": [], "window_days": None}))
    c.creator_submissions(7)
    _expect(rec.last["path"] == CREATOR + "/submissions", rec.last["path"])
    _expect(rec.last["params"] is None, rec.last["params"])
    try:
        c.creator_submissions(7, course_id=3)
    except TypeError:
        pass
    else:
        raise AssertionError("course_id= is gone")


def test_creator_reads_hit_their_routes():
    c, rec = make_client(lambda *_: (200, {"ok": True}))
    for name, args, path in READS:
        getattr(c, name)(*args)
        _expect(rec.last["method"] == "GET", f"{name}: {rec.last['method']}")
        _expect(rec.last["path"] == path, f"{name}: {rec.last['path']} != {path}")


def test_creator_reads_send_the_token():
    c, rec = make_client(lambda *_: (200, {"ok": True}))
    for name, args, _path in READS:
        getattr(c, name)(*args)
    for call in rec.calls:
        auth = call["headers"]["Authorization"]
        _expect(auth.startswith("Bearer mlk_author_"), auth)


def test_a_read_of_a_challenge_you_cannot_edit_raises_not_found():
    c, _rec = make_client(lambda *_: (404, {"error": "Challenge not found or unauthorized"}))
    for name in ("creator_challenge", "list_env_files", "creator_runs"):
        try:
            getattr(c, name)(7)
        except mlarena.exceptions.ChallengeNotFoundError as exc:
            _expect("not found" in str(exc).lower(), str(exc))
        else:
            raise AssertionError(f"{name} did not raise on a 404")


def test_creator_challenge_returns_the_three_sibling_rows():
    body = {
        "id": 7, "name": "Pong", "role": "owner",
        "configuration": {"submission_filename": "submission.csv"},
        "evaluation": {"metrics": [REWARD_SPEC], "window_days": None},
        "environment": {"benchmark_simulation_result_id": 41},
    }
    c, _rec = make_client(lambda *_: (200, body))
    got = c.creator_challenge(7)
    _expect(got["evaluation"]["metrics"] == [REWARD_SPEC], got)
    _expect(got["environment"]["benchmark_simulation_result_id"] == 41, got)
    # The evaluation is its own object, never flattened into the configuration.
    _expect("evaluation_metric" not in got["configuration"], got["configuration"])


def test_benchmark_status_is_the_run_and_its_checks():
    """`{run, checks}` as served (4.3.0): the run in the shape `creator_runs()`
    lists (None before the first run), the config's budgets checked against it."""
    run = {"simulation_result_id": 41, "job_status": "completed",
           "env_error_type": None,
           "submission_results": [{"submission_id": 3, "score": 1.5}]}
    check = {"key": "simulation_timeout_sec", "label": "Run wallclock", "configured": 360,
             "measured": 12.0, "ratio": 0.0333, "status": "ok", "message": "…"}
    c, rec = make_client(lambda *_: (200, {"run": run, "checks": [check]}))
    got = c.benchmark_status(7)
    _expect(rec.last["method"] == "GET" and rec.last["path"] == CREATOR + "/benchmark/status",
            rec.last)
    _expect(got["run"]["submission_results"][0]["score"] == 1.5, got)
    _expect(got["checks"][0]["status"] == "ok", got)

    c, _rec = make_client(lambda *_: (200, {"run": None, "checks": []}))
    _expect(c.benchmark_status(7) == {"run": None, "checks": []}, "no run yet")


# --------------------------------------------------------------------------- #
# The challenge config (4.3.0)
# --------------------------------------------------------------------------- #

def test_config_fields_and_schema_are_public_reads():
    field = {"key": "simulation_timeout_sec", "group": "evaluation",
             "writer": "creator", "capability": "runs", "running_editable": False,
             "in_file": True, "help": "…"}
    c, rec = make_client(lambda *_: (200, {"fields": [field]}))
    _expect(c.config_fields() == [field], "the registry rows")
    _expect(rec.last["method"] == "GET" and rec.last["path"] == "/creator_challenge/config_fields",
            rec.last)

    c, rec = make_client(lambda *_: (200, {"title": "challenge.toml", "properties": {}}))
    _expect(c.config_schema()["title"] == "challenge.toml", "the JSON Schema")
    _expect(rec.last["path"] == "/creator_challenge/config_schema.json", rec.last)


def test_export_config_returns_and_writes_the_toml():
    text = "#:schema x\nsimulation_timeout_sec = 600\n"
    c, rec = make_client(lambda *_: FakeResponse(200, text=text))
    _expect(c.export_config(7) == text, "the text")
    _expect(rec.last["method"] == "GET" and rec.last["path"] == CREATOR + "/config.toml", rec.last)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "challenge.toml")
        c.export_config(7, path=path)
        with open(path) as fh:
            _expect(fh.read() == text, "written to path")


def test_a_refused_challenge_toml_raises_with_the_line():
    error = {"error": "challenge.toml:2: unknown key 'bogus'"}
    c, _rec = make_client(lambda *_: (400, error))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "challenge.toml")
        with open(path, "w") as fh:
            fh.write("simulation_timeout_sec = 600\nbogus = 1\n")
        try:
            c.upload_env_file(7, path)
        except MLArenaError as exc:
            _expect(exc.status_code == 400 and "challenge.toml:2" in str(exc), str(exc))
        else:
            raise AssertionError("a refused file raises")


def test_update_settings_sends_required_files_and_refuses_the_dropped_key():
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(7, required_files=["y_test.csv"])
    _expect(rec.last["json"] == {"required_files": ["y_test.csv"]}, rec.last["json"])
    try:
        c.update_settings(7, env_max_time_per_step_second=1.5)
    except TypeError:
        pass
    else:
        raise AssertionError("env_max_time_per_step_second is gone (4.3.0)")


def test_a_file_owned_key_is_the_backend_400():
    error = {"error": "simulation_timeout_sec is set in challenge.toml (line 3); edit the file"}
    c, _rec = make_client(lambda *_: (400, error))
    try:
        c.update_settings(7, simulation_timeout_sec=300)
    except MLArenaError as exc:
        _expect("challenge.toml (line 3)" in str(exc), str(exc))
    else:
        raise AssertionError("a file-owned key raises")


def test_a_file_saved_by_content_goes_to_the_content_route():
    """The code editor's save is `PUT …/files/content` (JSON); the multipart
    upload is `PUT …/files`."""
    c, rec = make_client(lambda *_: (200, {"message": "ok", "filename": "env.py"}))
    c.update_env_file_content(7, "env.py", "x = 1\n")
    _expect((rec.last["method"], rec.last["path"], rec.last["json"])
            == ("PUT", CREATOR + "/env/files/content", {"filename": "env.py", "content": "x = 1\n"}),
            rec.last)
    c.update_benchmark_file_content(7, "agent.py", "class Agent: pass\n")
    _expect((rec.last["method"], rec.last["path"])
            == ("PUT", CREATOR + "/benchmark/files/content"), rec.last)


# --------------------------------------------------------------------------- #
# Deletes
# --------------------------------------------------------------------------- #

DELETES = [
    ("delete_env_file", (7, "helper.py"), CREATOR + "/env/files/helper.py"),
    ("delete_benchmark_file", (7, "agent.py"), CREATOR + "/benchmark/files/agent.py"),
    ("delete_dataset", (7, 3), CREATOR + "/datasets/3"),
    ("delete_challenge_image", (7,), CREATOR + "/image"),
    ("soft_delete_submission", (7, 42), CREATOR + "/submissions/42"),
    ("remove_challenge_assistant", (7, 9), CREATOR + "/assistants/9"),
]


def test_creator_deletes_hit_their_routes():
    c, rec = make_client(lambda *_: (200, {"message": "ok"}))
    for name, args, path in DELETES:
        getattr(c, name)(*args)
        _expect(rec.last["method"] == "DELETE", f"{name}: {rec.last['method']}")
        _expect(rec.last["path"] == path, f"{name}: {rec.last['path']} != {path}")


def test_a_refused_delete_raises_with_the_server_reason():
    c, _rec = make_client(lambda *_: (400, {"error": "Cannot delete env.py"}))
    try:
        c.delete_env_file(7, "env.py")
    except MLArenaError as exc:
        _expect("Cannot delete env.py" in str(exc), str(exc))
    else:
        raise AssertionError("delete_env_file did not raise on a 400")


# --------------------------------------------------------------------------- #
# Writes
# --------------------------------------------------------------------------- #

def test_check_env_posts_the_buffer():
    c, rec = make_client(lambda *_: (200, {"errors": []}))
    c.check_env(7, "class Env:\n    pass\n")
    _expect(rec.last["method"] == "POST", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/env/check", rec.last["path"])
    _expect(rec.last["json"] == {"content": "class Env:\n    pass\n"}, rec.last["json"])
    # The default reports the missing-source case rather than sending nothing.
    c.check_env(7)
    _expect(rec.last["json"] == {"content": ""}, rec.last["json"])


def test_clean_redeploy_actions_post_to_their_routes():
    c, rec = make_client(lambda *_: (200, {"submission_id": 42}))
    c.clean_redeploy_submission(7, 42)
    _expect(rec.last["method"] == "POST", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/submissions/42/clean_redeploy",
            rec.last["path"])

    c.clean_redeploy_all(7)
    _expect(rec.last["path"] == CREATOR + "/submissions/clean_redeploy_all",
            rec.last["path"])


def test_add_challenge_assistant_sends_the_username():
    c, rec = make_client(lambda *_: (201, {"user_id": 9, "username": "ta"}))
    c.add_challenge_assistant(7, "ta")
    _expect(rec.last["method"] == "POST", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/assistants", rec.last["path"])
    _expect(rec.last["json"] == {"username": "ta"}, rec.last["json"])


def test_challenge_assistant_candidates_and_invitations():
    c, rec = make_client(lambda *_: (200, [{"user_id": 9, "username": "ta", "avatar_key": None}]))
    out = c.search_challenge_assistant_candidates(7, "ta")
    _expect(rec.last["path"] == CREATOR + "/assistants/candidates", rec.last["path"])
    _expect(rec.last["params"] == {"q": "ta"}, rec.last["params"])
    _expect(out[0]["user_id"] == 9, out)

    c, rec = make_client(lambda *_: (201, {"id": 4, "email": "lea@example.org"}))
    out = c.invite_challenge_assistant(7, "lea@example.org")
    _expect(rec.last["method"] == "POST", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/assistants/invitations", rec.last["path"])
    _expect(rec.last["json"] == {"email": "lea@example.org"}, rec.last["json"])
    _expect(out["id"] == 4, out)

    c, rec = make_client(lambda *_: (200, []))
    _expect(c.challenge_assistant_invitations(7) == [], "invitations")
    _expect(rec.last["path"] == CREATOR + "/assistants/invitations", rec.last["path"])

    c, rec = make_client(lambda *_: (200, {"message": "Invitation cancelled"}))
    c.cancel_challenge_assistant_invitation(7, 4)
    _expect(rec.last["method"] == "DELETE", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/assistants/invitations/4", rec.last["path"])


def test_challenge_image_writes_the_bytes_it_got():
    png = b"\x89PNG\r\n\x1a\nbody"
    c, rec = make_client(lambda *_: FakeResponse(200, {}, content=png))
    with tempfile.TemporaryDirectory() as tmp:
        path = c.challenge_image(7, tmp)
        _expect(path.endswith("miniature.png"), path)
        with open(path, "rb") as fh:
            _expect(fh.read() == png, "image bytes round-trip")
    _expect(rec.last["path"] == CREATOR + "/image", rec.last["path"])


# --------------------------------------------------------------------------- #
# Settings + configuration: the payload keys are the column names
# --------------------------------------------------------------------------- #

def test_update_settings_sends_the_column_names():
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(
        7,
        metrics=[RMSE_SPEC],
        window_days=30,
        episode_budget_brackets=[[1.0, 3], [0.3, 10]],
        max_upload_files=4,
    )
    _expect(rec.last["method"] == "PUT", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/settings", rec.last["path"])
    _expect(rec.last["json"] == {
        "metrics": [RMSE_SPEC],
        "window_days": 30,
        "episode_budget_brackets": [[1.0, 3], [0.3, 10]],
        "max_upload_files": 4,
    }, rec.last["json"])


def test_update_settings_removed_score_kwargs_raise_naming_metrics():
    """SDK 4.0.0 (D5): the six legacy score keywords are gone, no alias. Each
    raises a TypeError that points at `metrics`, before any request."""
    removed = {
        "metric": "rmse", "metric2": "mae", "is_elo_score": True,
        "metric_order": "asc", "frontend_precision": 3,
        "metrics_schema": [{"key": "rmse"}],
    }
    for name, value in removed.items():
        c, rec = make_client()
        try:
            c.update_settings(7, **{name: value})
        except TypeError as exc:
            _expect("metrics=" in str(exc), str(exc))
            _expect(name in str(exc), str(exc))
            _expect(rec.calls == [], "no request was sent")
        else:
            raise AssertionError(f"update_settings still accepts {name}=")
    # Mixed with the new keyword, still refused: no silent drop.
    c, rec = make_client()
    try:
        c.update_settings(7, metrics=[RMSE_SPEC], metric_order="asc")
    except TypeError:
        _expect(rec.calls == [], "no request was sent")
    else:
        raise AssertionError("update_settings dropped metric_order= silently")


def test_update_settings_has_no_elo_keyword():
    """The Elo parameters are platform constants (SDK 4.12.0): the keywords
    are gone, and passing one sends nothing."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    for name in ("elo_k_factor", "elo_d0", "elo_alpha", "elo_beta", "elo_momentum",
                 "elo_initial_variance", "elo_initial_score"):
        try:
            c.update_settings(7, metrics=RATED_METRICS, **{name: 16})
        except TypeError:
            _expect(rec.calls == [], "no request was sent")
        else:
            raise AssertionError(f"update_settings accepted {name}=")


def test_update_challenge_sends_is_award_points():
    c, rec = make_client(lambda *_: (200, {"ok": True}))
    c.update_challenge(7, is_award_points=False)
    _expect(rec.last["json"] == {"is_award_points": False}, rec.last["json"])


def test_update_challenge_sends_is_final_board_shown():
    c, rec = make_client(lambda *_: (200, {"message": "Challenge updated successfully"}))
    c.update_challenge(7, is_final_board_shown=True)
    _expect(rec.last["method"] == "PUT", rec.last)
    _expect(rec.last["json"] == {"is_final_board_shown": True}, rec.last["json"])


def test_update_challenge_does_not_publish():
    """Making a challenge public is an admin's (the in-repo admin client):
    the published SDK has no keyword for it, and sends nothing."""
    c, rec = make_client(lambda *_: (200, {"ok": True}))
    try:
        c.update_challenge(7, is_public=True)
    except TypeError:
        _expect(rec.calls == [], "no request was sent")
    else:
        raise AssertionError("update_challenge accepted is_public=")


def test_make_challenge_private_withdraws_it():
    c, rec = make_client(lambda *_: (200, {"message": "Challenge updated successfully"}))
    c.make_challenge_private(7)
    _expect((rec.last["method"], rec.last["path"], rec.last["json"])
            == ("PUT", "/creator_challenge/challenge/7", {"is_public": False}), rec.last)


def test_update_settings_without_a_field_raises_before_any_request():
    c, rec = make_client()
    try:
        c.update_settings(7)
    except MLArenaError:
        _expect(rec.calls == [], "no request was sent")
    else:
        raise AssertionError("update_settings accepted an empty update")


def test_update_settings_refuses_the_old_evaluation_prefix():
    """The rename is a hard cut: `evaluation_metric` is not a kwarg any more."""
    c, _rec = make_client()
    try:
        c.update_settings(7, evaluation_metric="rmse")
    except TypeError:
        pass
    else:
        raise AssertionError("update_settings still accepts evaluation_metric")


# The keys only an admin may write (`ADMIN_ONLY_KEYS`): 4.27.0 took them out
# of the published SDK (CLAUDE.md, the parity rule).
ADMIN_ONLY_KEYS = (
    "data_source_enabled", "data_source_url", "data_source_asset",
    "data_source_filter", "data_source_history_hours", "batch_cron",
    "datagouv_topic_id", "env_gpu_count", "agent_gpu_count",
    "gpu_memory_limit", "docker_image_env_runtime_id",
)


def test_update_settings_holds_no_admin_only_key():
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    for name in ADMIN_ONLY_KEYS:
        try:
            c.update_settings(7, **{name: None})
        except TypeError:
            pass
        else:
            raise AssertionError(f"update_settings accepts the admin key {name}=")
    _expect(rec.calls == [], "no request was sent")


def test_the_admin_methods_are_gone():
    """Creating an open challenge and listing an example are an admin's:
    the console does them, and the published SDK says so before any request."""
    c, rec = make_client()
    for call in (lambda: c.create_challenge("Maze", "file_v1"),
                 lambda: c.create_competition("Maze", "file_v1"),
                 lambda: c.list_course_as_example(7)):
        try:
            call()
        except MLArenaError as exc:
            _expect("an admin operation, done in the console" in str(exc), str(exc))
            _expect("add_course_challenge" in str(exc), str(exc))
        else:
            raise AssertionError("expected MLArenaError")
    _expect(rec.calls == [], "no request was sent")


def test_update_settings_sends_the_run_limit_fields():
    """The agent-call deadline and step budget (creator keys since 4.3.0) go
    through PUT /settings under their column names."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(
        7,
        agent_max_time_per_step_second=0.25,
        simulation_max_steps=500,
    )
    _expect(rec.last["path"] == CREATOR + "/settings", rec.last["path"])
    _expect(rec.last["json"] == {
        "agent_max_time_per_step_second": 0.25,
        "simulation_max_steps": 500,
    }, rec.last["json"])


RUNTIME_KWARGS = {
    "machine_id": 3,
    "env_cpu_request": "500m", "env_cpu_limit": "1",
    "env_memory_request": "512Mi", "env_memory_limit": "1Gi",
    "agent_cpu_request": "250m", "agent_cpu_limit": "500m",
    "agent_memory_request": "256Mi", "agent_memory_limit": "512Mi",
    "agent_ephemeral_storage_limit": "1Gi",
    "number_of_agents": 2, "render_delay_second": 0.05,
}


def test_update_settings_sends_the_runtime_fields():
    """The machine, the sizing columns and the seat count go through PUT
    /settings under their column names (machine_model D7)."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(7, **RUNTIME_KWARGS)
    _expect(rec.last["method"] == "PUT", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/settings", rec.last["path"])
    _expect(rec.last["json"] == RUNTIME_KWARGS, rec.last["json"])


def test_update_settings_window_days_none_removes_the_window():
    """`window_days=None` is an explicit null (the board goes back to no
    window, as the console can do); omitting it sends nothing."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(7, window_days=None)
    _expect(rec.last["json"] == {"window_days": None}, rec.last["json"])
    c.update_settings(7, window_days=30)
    _expect(rec.last["json"] == {"window_days": 30}, rec.last["json"])
    c.update_settings(7, simulation_timeout_sec=60)
    _expect(rec.last["json"] == {"simulation_timeout_sec": 60}, rec.last["json"])


def test_update_settings_sends_hide_agent_output_on_evaluation():
    """The D8 switch is a config key of the evaluation row: sent under its
    column name, False included (an explicit off), omitted when not passed."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(7, hide_agent_output_on_evaluation=True)
    _expect(rec.last["method"] == "PUT", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/settings", rec.last["path"])
    _expect(rec.last["json"] == {"hide_agent_output_on_evaluation": True},
            rec.last["json"])
    c.update_settings(7, hide_agent_output_on_evaluation=False)
    _expect(rec.last["json"] == {"hide_agent_output_on_evaluation": False},
            rec.last["json"])


def test_update_settings_refuses_engine_id():
    """Engines became machines: no silent id mapping."""
    c, _rec = make_client()
    try:
        c.update_settings(7, engine_id=3)
    except TypeError:
        pass
    else:
        raise AssertionError("update_settings accepts engine_id")


def test_update_challenge_configuration_is_gone():
    """The 4.1.0 deprecated alias was removed at 4.2.0."""
    _expect(not hasattr(mlarena.client.MLArenaClient, "update_challenge_configuration"),
            "update_challenge_configuration still defined")


def test_machines_lists_the_visible_queues():
    price = {"id": 1, "valid_from_ts": "2026-12-22T00:00:00Z",
             "credits_per_cpu_minute": "0.4800", "credits_per_gpu_minute": "0.0000",
             "credits_per_pod_minute": "0.2000", "source_note": "e2-highcpu-4"}
    rows = [{"id": 3, "name": "small", "kernels": [], "price": price}]
    c, rec = make_client(lambda *_: (200, rows))
    _expect(c.machines() == rows, "rows as served")
    # What time on the machine costs, as the docstring names it.
    for key in ("price", *price):
        _expect(f"`{key}`" in mlarena.client.MLArenaClient.machines.__doc__, key)
    _expect((rec.last["method"], rec.last["path"]) == ("GET", "/machines/"),
            (rec.last["method"], rec.last["path"]))
    _expect(rec.last["params"] == {}, rec.last["params"])
    c.machines(kernel_version="flex_v1")
    _expect(rec.last["params"] == {"kernel_version": "flex_v1"}, rec.last["params"])


def test_machines_refusal_carries_the_reply():
    c, _ = make_client(lambda *_: (400, {"error": "Unknown kernel_version 'x'"}))
    try:
        c.machines(kernel_version="x")
    except MLArenaError as exc:
        _expect(exc.status_code == 400, exc.status_code)
    else:
        raise AssertionError("expected MLArenaError")


def test_update_settings_sends_the_agent_runtime_set_and_default():
    """docs/agent_runtime_choice.md: the offered set and the default go
    through PUT /settings under their config-key names; None is not sent."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(7, agent_runtime_ids=[3, 5], default_agent_runtime_id=5)
    _expect(rec.last["path"] == CREATOR + "/settings", rec.last["path"])
    _expect(rec.last["json"] == {"agent_runtime_ids": [3, 5], "default_agent_runtime_id": 5},
            rec.last["json"])
    c.update_settings(7, default_agent_runtime_id=3)
    _expect(rec.last["json"] == {"default_agent_runtime_id": 3}, rec.last["json"])


def test_agent_runtimes_lists_the_kernel_catalogue():
    rows = [{"id": 3, "language": "python", "language_version": "3.12", "framework": "none",
             "framework_version": "none", "custom_pkg": "none", "requirement": "", "display_name": "No framework",
             "packages": []}]
    c, rec = make_client(lambda *_: (200, rows))
    got = c.agent_runtimes()
    got = got.to_dict("records") if hasattr(got, "to_dict") else got
    _expect(got == rows, got)
    _expect((rec.last["method"], rec.last["path"]) == ("GET", "/agent-runtimes"),
            (rec.last["method"], rec.last["path"]))
    _expect(rec.last["params"] == {"kernel_version": "flex_v1"}, rec.last["params"])
    c.agent_runtimes(kernel_version="file_v1")
    _expect(rec.last["params"] == {"kernel_version": "file_v1"}, rec.last["params"])


def test_agent_runtimes_refusal_carries_the_reply():
    c, _ = make_client(lambda *_: (400, {"error": "Unknown kernel_version 'x'"}))
    try:
        c.agent_runtimes(kernel_version="x")
    except MLArenaError as exc:
        _expect(exc.status_code == 400, exc.status_code)
    else:
        raise AssertionError("expected MLArenaError")


def test_no_engine_left_in_the_public_docstrings():
    """engine → machine (machine_model): the kinds, challenge and creator
    docstrings name the served keys."""
    cls = mlarena.client.MLArenaClient
    for name in ("challenge", "creator_challenge", "available_kinds",
                 "challenges"):
        doc = getattr(cls, name).__doc__
        _expect("engine" not in doc.lower(), f"{name}: {doc}")
    _expect("has_machine" in cls.available_kinds.__doc__, "has_machine")
    _expect("runtime_presets" in cls.available_kinds.__doc__, "runtime_presets")
    _expect("machine_name" in cls.creator_challenge.__doc__, "machine_name")


def test_replays_sends_only_the_passed_keys():
    c, rec = make_client(lambda *_: (200, {"replays": [], "challenge_context": {}}))
    c.replays(7)
    _expect(rec.last["path"] == "/challenges/7/replays", rec.last["path"])
    _expect(rec.last["params"] == {"limit": 12}, rec.last["params"])
    c.replays(7, limit=5, before_simulation_result_id=900, mine=True)
    _expect(rec.last["params"] == {"limit": 5, "before_simulation_result_id": 900,
                                   "mine": "true"}, rec.last["params"])
    _expect(rec.last["headers"]["Authorization"].startswith("Bearer "), "token")
    c.replays(7, order="score")
    _expect(rec.last["params"] == {"limit": 12, "order": "score"}, rec.last["params"])
    c.replays(7, per_submission=True, mine=True)
    _expect(rec.last["params"] == {"limit": 12, "mine": "true", "per_submission": "true"},
            rec.last["params"])


def test_latest_replays_reads_the_public_challenges_newest():
    row = {"challenge_id": 7, "challenge_name": "arena", "run": {"simulation_result_id": 3},
           "challenge_context": {}}
    c, rec = make_client(lambda *_: (200, {"replays": [row]}))
    _expect(c.latest_replays()["replays"] == [row], "as served")
    _expect((rec.last["method"], rec.last["path"]) == ("GET", "/challenges/replays"),
            rec.last["path"])
    _expect(rec.last["params"] == {"limit": 1}, rec.last["params"])
    c.latest_replays(limit=5)
    _expect(rec.last["params"] == {"limit": 5}, rec.last["params"])
    c.latest_replays(limit=6, one_per_challenge=True)
    _expect(rec.last["params"] == {"limit": 6, "one_per_challenge": "true"}, rec.last["params"])


def test_replay_reads_one_run():
    c, rec = make_client(lambda *_: (200, {"run": {"simulation_result_id": 3}}))
    _expect(c.replay(7, 3)["run"]["simulation_result_id"] == 3, "as served")
    _expect((rec.last["method"], rec.last["path"]) == ("GET", "/challenges/7/replays/3"),
            rec.last["path"])


FOOTPRINT = {
    "last_30d": {"runs": 120, "metered_runs": 96, "agent_energy_wh": 14.2,
                 "env_energy_wh": 3.1, "agent_co2e_g": 0.8, "env_co2e_g": 0.2},
    "since_start": {"runs": 900, "metered_runs": 96, "agent_energy_wh": 14.2,
                    "env_energy_wh": 3.1, "agent_co2e_g": 0.8, "env_co2e_g": 0.2},
}


def test_challenge_footprint_reads_the_public_route():
    c, rec = make_client(lambda *_: (200, FOOTPRINT), scope="user")
    _expect(c.challenge_footprint(7) == FOOTPRINT, "as served")
    _expect((rec.last["method"], rec.last["path"]) == ("GET", "/challenges/7/footprint"),
            rec.last["path"])
    _expect(rec.last["headers"]["Authorization"].startswith("Bearer "), "token")
    _expect("params" not in rec.last or rec.last["params"] is None, rec.last.get("params"))


def test_challenge_footprint_refusals():
    from mlarena.exceptions import ChallengeNotFoundError
    c, _ = make_client(lambda *_: (404, {"error": "Challenge not found"}), scope="user")
    try:
        c.challenge_footprint(7)
    except ChallengeNotFoundError as exc:
        _expect(exc.status_code == 404, exc.status_code)
    else:
        raise AssertionError("a 404 did not raise")
    c, _ = make_client(lambda *_: (500, {"error": "boom"}), scope="user")
    try:
        c.challenge_footprint(7)
    except MLArenaError as exc:
        _expect(exc.status_code == 500 and "challenge_footprint" in str(exc), str(exc))
    else:
        raise AssertionError("a 500 did not raise")


PUBLIC_REPLAY_RUN = {
    "simulation_result_id": 41,
    "created_at_ts": "2026-10-04T08:00:00Z",
    "env_nb_steps": 211,
    "replay": {"render_format": "video_mp4", "signed_url": "https://r2/z?sig",
               "render_size_bytes": 5},
    "submission_results": [{
        "id": 7, "submission_id": 3, "submission_name": "ppo", "user_name": "alice",
        "agent_attached_player_id": 0, "env_player_name": "player_0", "score": 0.4,
        "game_outcome": "winner", "final_rank": 1,
    }],
}


def test_replays_and_download_replay_take_the_public_row():
    """The gallery serves the public `ReplayRun` (no metrics or diagnostics):
    returned as served, and `download_replay` needs nothing more from it."""
    page = {"replays": [PUBLIC_REPLAY_RUN],
            "challenge_context": {"metrics": [], "number_of_agents": 2,
                                  "render_delay_second": 0.1}}
    c, _ = make_client(lambda *_: (200, page))
    _expect(c.replays(7) == page, "as served")
    c._request = lambda *a, **k: FakeResponse(200, content=b"mp4")
    with tempfile.TemporaryDirectory() as tmp:
        path = c.download_replay(PUBLIC_REPLAY_RUN, tmp)
        _expect(path.name == "41.mp4" and path.read_bytes() == b"mp4", path)


def test_recent_replays_is_a_deprecated_alias_of_replays():
    import warnings
    c, rec = make_client(lambda *_: (200, {"replays": []}))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        c.recent_replays(7, limit=5)
    _expect(any(issubclass(w.category, DeprecationWarning) for w in caught), caught)
    _expect(rec.last["path"] == "/challenges/7/replays", rec.last["path"])
    _expect(rec.last["params"] == {"limit": 5}, rec.last["params"])


def test_download_replay_names_the_file_by_format():
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return FakeResponse(200, content=b"bytes")

    c, _ = make_client()
    c._request = fake_request
    with tempfile.TemporaryDirectory() as tmp:
        for fmt, suffix in (("frames_v2", ".frames.mp"), ("video_mp4", ".mp4"),
                            ("image_png", ".png")):
            run = {"simulation_result_id": 41,
                   "replay": {"render_format": fmt, "signed_url": "https://r2/x?sig",
                              "render_size_bytes": 5}}
            path = c.download_replay(run, tmp)
            _expect(path.name == f"41{suffix}", path)
            _expect(path.read_bytes() == b"bytes", "streamed as is")
        _expect(sorted(os.listdir(tmp)) == ["41.frames.mp", "41.mp4", "41.png"],
                os.listdir(tmp))
    method, url, kwargs = calls[-1]
    _expect((method, url) == ("GET", "https://r2/x?sig"), url)
    _expect("headers" not in kwargs, "no token to the storage")


def test_download_replay_refusals():
    c, _ = make_client()
    try:
        c.download_replay({"simulation_result_id": 1, "replay": None}, ".")
    except ValueError as exc:
        _expect("has no replay" in str(exc), exc)
    else:
        raise AssertionError("expected ValueError")
    c._request = lambda *a, **k: FakeResponse(403)
    with tempfile.TemporaryDirectory() as tmp:
        run = {"simulation_result_id": 2,
               "replay": {"render_format": "video_mp4", "signed_url": "https://r2/y",
                          "render_size_bytes": 1}}
        try:
            c.download_replay(run, tmp)
        except MLArenaError as exc:
            _expect(exc.status_code == 403, exc.status_code)
        else:
            raise AssertionError("expected MLArenaError")
        _expect(os.listdir(tmp) == [], "nothing written")


def test_agent_template_returns_the_served_template():
    c, rec = make_client(lambda *_: (200, {"agent_template": "class Agent: ..."}))
    _expect(c.agent_template(7) == {"agent_template": "class Agent: ..."},
            "reply as served")
    _expect((rec.last["method"], rec.last["path"])
            == ("GET", CREATOR + "/agent-template"), rec.last["path"])


def test_set_scoring_form_sends_the_choice_under_the_column_names():
    state = {"scoring_metric": "rmse", "env_state": "generated", "can_generate": True}
    c, rec = make_client(lambda *_: (200, state))
    _expect(c.set_scoring_form(7, "rmse", "price", "house_id") == state, "reply as served")
    _expect((rec.last["method"], rec.last["path"]) == ("PUT", CREATOR + "/scoring-form"),
            rec.last["path"])
    _expect(rec.last["json"] == {
        "scoring_metric": "rmse", "scoring_target_column": "price",
        "scoring_id_column": "house_id",
    }, rec.last["json"])

    c.set_scoring_form(7, "accuracy", "label", "id", submission_filename="predictions.csv")
    _expect(rec.last["json"] == {
        "scoring_metric": "accuracy", "scoring_target_column": "label",
        "scoring_id_column": "id", "submission_filename": "predictions.csv",
    }, rec.last["json"])

    # Sent only when given, False included: left out, the recorded choice stays.
    for private in (True, False):
        c.set_scoring_form(7, "rmse", "price", "house_id", scoring_private_ground_truth=private)
        _expect(rec.last["json"] == {
            "scoring_metric": "rmse", "scoring_target_column": "price",
            "scoring_id_column": "house_id", "scoring_private_ground_truth": private,
        }, rec.last["json"])


def test_set_scoring_form_on_an_edited_env_raises_with_the_reason():
    """After a hand edit of env.py the route answers 409 and writes nothing."""
    c, _ = make_client(lambda *_: (409, {"error": "env.py was edited by hand"}))
    try:
        c.set_scoring_form(7, "mae", "price", "house_id")
    except MLArenaError as exc:
        _expect(exc.status_code == 409, exc.status_code)
        _expect("edited by hand" in str(exc), str(exc))
    else:
        raise AssertionError("a 409 must raise")


def test_a_ground_truth_missing_a_column_raises_with_the_column():
    c, _ = make_client(lambda *_: (
        400, {"error": "y_test.csv has no column 'price' (the scored column)"}))
    try:
        c.set_scoring_form(7, "rmse", "price", "house_id")
    except MLArenaError as exc:
        _expect("no column 'price'" in str(exc), str(exc))
    else:
        raise AssertionError("a 400 must raise")


def test_generate_scoring_baseline_posts_and_returns_the_reply():
    reply = {"message": "Baseline submission.csv written to the benchmark files",
             "filename": "submission.csv", "prediction": "200.0", "row_count": 3,
             "replaced_previous": False}
    c, rec = make_client(lambda *_: (200, reply))
    _expect(c.generate_scoring_baseline(7) == reply, "reply as served")
    _expect((rec.last["method"], rec.last["path"])
            == ("POST", CREATOR + "/scoring-form/baseline"), rec.last["path"])
    _expect(rec.last.get("json") is None, rec.last.get("json"))

    c, _ = make_client(lambda *_: (400, {"error": "Upload the ground truth (y_test.csv) first"}))
    try:
        c.generate_scoring_baseline(7)
    except MLArenaError as exc:
        _expect("y_test.csv" in str(exc), str(exc))
    else:
        raise AssertionError("a 400 must raise")


def test_end_challenge_puts_to_its_route():
    c, rec = make_client(lambda *_: (200, {"message": "Challenge ended successfully"}))
    c.end_challenge(7)
    _expect(rec.last["method"] == "PUT", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/end", rec.last["path"])


def test_update_challenge_end_date_ts_is_sent_only_when_passed_and_none_clears_it():
    c, rec = make_client()
    c.update_challenge(7, end_date_ts="2026-12-01T18:00:00Z")
    _expect(rec.last["json"] == {"end_date_ts": "2026-12-01T18:00:00Z"}, rec.last["json"])
    c.update_challenge(7, end_date_ts=None)
    _expect(rec.last["json"] == {"end_date_ts": None}, rec.last["json"])
    c.update_challenge(7, description="d")
    _expect(rec.last["json"] == {"description": "d"}, rec.last["json"])


def test_challenges_passes_the_ended_status():
    c, rec = make_client(lambda *_: (200, {"items": [], "metadata": {
        "page": 1, "per_page": 24, "total": 0, "total_pages": 0,
        "has_next": False, "has_prev": False}}))
    c.challenges(status="ended", page=1)
    _expect(rec.last["params"]["status"] == "ended", rec.last["params"])


def test_challenges_filters_by_organization_on_every_page():
    pages = iter([True, False])
    c, rec = make_client(lambda *_: (200, {"items": [], "organizations": [], "metadata": {
        "has_next": next(pages)}}))
    c.challenges(organization="open-data-university")
    _expect(rec.last["params"]["page"] == 2, rec.last["params"])
    _expect(rec.last["params"]["organization"] == "open-data-university", rec.last["params"])

    c, rec = make_client(lambda *_: (200, {"items": [], "organizations": [], "metadata": {
        "has_next": False}}))
    c.challenges(page=1)
    _expect("organization" not in rec.last["params"], rec.last["params"])


def test_start_challenge_can_restart_and_rescore_in_one_call():
    c, rec = make_client(lambda *_: (200, {"message": "ok", "clean_redeploy": None}))
    c.start_challenge(7)
    _expect(rec.last["method"] == "PUT", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/start", rec.last["path"])
    _expect(rec.last["params"] is None, rec.last["params"])

    c.start_challenge(7, clean_redeploy_all=True)
    _expect(rec.last["path"] == CREATOR + "/start", rec.last["path"])
    _expect(rec.last["params"] == {"clean_redeploy_all": "true"}, rec.last["params"])


def test_clean_redeploy_all_dry_run_is_a_query_parameter():
    c, rec = make_client(lambda *_: (200, {"dry_run": True, "total": 3,
                                           "redeployed": [], "failed": []}))
    out = c.clean_redeploy_all(7, dry_run=True)
    _expect(rec.last["method"] == "POST", rec.last["method"])
    _expect(rec.last["path"] == CREATOR + "/submissions/clean_redeploy_all", rec.last["path"])
    _expect(rec.last["params"] == {"dry_run": "true"}, rec.last["params"])
    _expect(out["total"] == 3, out)
    c.clean_redeploy_all(7)
    _expect(rec.last["params"] is None, rec.last["params"])


def test_the_scoring_update_archive_and_delete_methods_hit_their_routes():
    c, rec = make_client(lambda *_: (200, {"ok": True}))
    for method, verb, suffix in (
        ("scoring_update", "GET", "/scoring_update"),
        ("cancel_runs_in_flight", "POST", "/runs/cancel_in_flight"),
        ("archive_challenge", "POST", "/archive"),
        ("unarchive_challenge", "POST", "/unarchive"),
        ("challenge_deletion", "GET", "/deletion"),
        ("delete_challenge", "DELETE", ""),
    ):
        getattr(c, method)(7)
        _expect(rec.last["method"] == verb, (method, rec.last["method"]))
        _expect(rec.last["path"] == CREATOR + suffix, (method, rec.last["path"]))
        _expect(rec.last.get("json") is None, (method, rec.last.get("json")))


def test_the_env_update_methods_hit_their_routes():
    c, rec = make_client(lambda *_: (200, {"ok": True}))
    for method, verb, suffix in (
        ("env_update", "GET", "/env/update"),
        ("cancel_env_update", "DELETE", "/env/update"),
        ("revert_env", "POST", "/env/revert"),
    ):
        getattr(c, method)(7)
        _expect(rec.last["method"] == verb, (method, rec.last["method"]))
        _expect(rec.last["path"] == CREATOR + suffix, (method, rec.last["path"]))
        _expect(rec.last.get("json") is None, (method, rec.last.get("json")))
    c.env_revisions(7, offset=30, limit=10)
    _expect(rec.last["method"] == "GET" and rec.last["path"] == CREATOR + "/env/revisions", rec.last)
    _expect(rec.last["params"] == {"offset": 30, "limit": 10}, rec.last["params"])


def test_clean_redeploy_all_takes_the_revision_filter():
    c, rec = make_client(lambda *_: (200, {"dry_run": True, "total": 1, "redeployed": [], "failed": []}))
    c.clean_redeploy_all(7, dry_run=True, scored_by_another_revision=True)
    _expect(rec.last["params"] == {"dry_run": "true", "scored_by_another_revision": "true"},
            rec.last["params"])
    c.clean_redeploy_all(7, scored_by_another_revision=True)
    _expect(rec.last["params"] == {"scored_by_another_revision": "true"}, rec.last["params"])


def test_wait_for_env_update_polls_until_in_place_settled_and_judged():
    states = [{"step": step, "message": step} for step in ("waiting_runs", "settling", "checking", "live")]
    c, rec = make_client(lambda *_: (200, states.pop(0)))
    out = c.wait_for_env_update(7, timeout=5, poll_interval=0)
    _expect(out["step"] == "live" and states == [], (out, states))


def test_a_refused_delete_carries_the_counts():
    # The 409 of `DELETE …/challenge/{id}` (creator_challenge/deletion.py).
    lesson = {"id": 31, "title": "Week 2", "module_id": 5, "course_id": 3}
    body = {"error": "The challenge cannot be deleted while it has 2 submission(s). "
                     "A lesson names this challenge: remove its card from lesson "
                     "'Week 2' first.",
            "status": "draft", "submission_count": 2, "team_count": 0,
            "lesson_count": 1, "lessons": [lesson], "runs_in_flight": 0}
    c, _rec = make_client(lambda *_: (409, body))
    try:
        c.delete_challenge(7)
    except MLArenaError as exc:
        _expect(exc.status_code == 409, exc.status_code)
        _expect(exc.body["submission_count"] == 2, exc.body)
        _expect(exc.body["lessons"] == [lesson], exc.body)
        _expect("remove its card" in str(exc), str(exc))
    else:
        raise AssertionError("delete_challenge did not raise on a 409")


def test_a_credits_refusal_carries_its_reason():
    """Every 409 at zero credits has `reason: "out_of_credits"` beside
    `error` (services/credit_refusals.py); the exception's `.body` is the
    reply, so a caller tells it from the method's other 409s."""
    sentence = "The owner of this challenge has no credits left. They can ask for more from Usage."
    c, _rec = make_client(lambda *_: (409, {"error": sentence, "reason": "out_of_credits"}))
    for call in (
        lambda: c.run_benchmark(7),
        lambda: c.clean_redeploy_submission(7, 11),
        lambda: c.clean_redeploy_all(7),
        lambda: c.update_env_file_content(7, "env.py", "x = 1\n"),
        lambda: c.delete_env_file(7, "data.csv"),
        lambda: c.revert_env(7),
        lambda: c.set_scoring_form(7, "rmse", "price", "house_id"),
    ):
        try:
            call()
        except MLArenaError as exc:
            _expect(exc.status_code == 409, exc.status_code)
            _expect(exc.body["reason"] == "out_of_credits", exc.body)
            _expect(sentence in str(exc), str(exc))
        else:
            raise AssertionError("a 409 must raise")



# --------------------------------------------------------------------------- #
# Added matches and the matchmaking schedule (4.34.0)
# --------------------------------------------------------------------------- #

def test_add_challenge_match_posts_the_seats_and_returns_the_queued_run():
    run = {"simulation_result_id": 52, "added_by": "staff", "submission_results": []}
    c, rec = make_client(lambda *_: (201, run))
    _expect(c.add_challenge_match(7, [21, 22, 23]) == run, "the run is returned")
    _expect((rec.last["method"], rec.last["path"], rec.last["json"])
            == ("POST", CREATOR + "/runs", {"submission_ids": [21, 22, 23]}), rec.last)


def test_add_challenge_match_refusal_carries_the_body():
    body = {"error": "The owner has no credits left.", "reason": "out_of_credits"}
    c, _ = make_client(lambda *_: (409, body))
    try:
        c.add_challenge_match(7, [21, 22])
    except MLArenaError as exc:
        _expect(exc.status_code == 409, exc.status_code)
        _expect(exc.body["reason"] == "out_of_credits", exc.body)
        _expect("add_challenge_match failed" in str(exc), str(exc))
    else:
        raise AssertionError("a 409 must raise")


# --------------------------------------------------------------------------- #
# The private evaluation (4.38.0)
# --------------------------------------------------------------------------- #

def test_private_evaluation_posts_the_ids_it_is_given():
    answer = {"queued": [3, 4], "refused": []}
    c, rec = make_client(lambda *_: (200, answer))
    _expect(c.private_evaluation(7, submission_ids=[3, 4]) == answer, "the answer is returned")
    _expect((rec.last["method"], rec.last["path"], rec.last["json"])
            == ("POST", CREATOR + "/private_evaluation", {"submission_ids": [3, 4]}), rec.last)


def test_private_evaluation_all_posts_all():
    c, rec = make_client(lambda *_: (200, {"queued": [], "refused": []}))
    c.private_evaluation(7, all=True)
    _expect((rec.last["path"], rec.last["json"]) == (CREATOR + "/private_evaluation", {"all": True}),
            rec.last)


def test_a_refused_private_evaluation_raises_with_the_server_reason():
    body = {"error": "Private evaluation scores the submissions of an opened challenge: "
                     "start it first.", "reason": "challenge_not_started"}
    c, _ = make_client(lambda *_: (409, body))
    try:
        c.private_evaluation(7, all=True)
    except MLArenaError as exc:
        _expect(exc.status_code == 409, exc.status_code)
        _expect(exc.body["reason"] == "challenge_not_started", exc.body)
    else:
        raise AssertionError("a 409 must raise")


def test_update_settings_sends_the_matchmaking_keys():
    """The schedule of the rounds and the participants' switch are config
    keys under their column names; False is sent, None is not."""
    c, rec = make_client(lambda *_: (200, {"configuration": {}, "evaluation": {}}))
    c.update_settings(7, matchmaking_interval_minutes=60, matchmaking_max_runs=30,
                      added_matches_enabled=False)
    _expect(rec.last["path"] == CREATOR + "/settings", rec.last["path"])
    _expect(rec.last["json"] == {
        "matchmaking_interval_minutes": 60,
        "matchmaking_max_runs": 30,
        "added_matches_enabled": False,
    }, rec.last["json"])
    c.update_settings(7, matchmaking_max_runs=5, added_matches_enabled=None)
    _expect(rec.last["json"] == {"matchmaking_max_runs": 5}, rec.last["json"])


def _run_all():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    failures = 0
    for fn in tests:
        try:
            fn()
            print(f"  PASS  {fn.__name__}")
        except Exception as exc:  # noqa: BLE001 — test runner reports all failures
            failures += 1
            print(f"  FAIL  {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    return failures


if __name__ == "__main__":
    sys.exit(1 if _run_all() else 0)
