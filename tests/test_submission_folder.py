"""A folder as a submission: `agent.py` at its root, packages and data below
it, sent in one archive (`PUT …/bundle`). A file's name is its path in the
folder (`my_agent/policy.py`) in every method that names one.
"""
import io
import os
import zipfile

import pytest

import mlarena
from mlarena.exceptions import MLArenaError, SubmissionError, SubmissionNotFoundError

FILES = {
    "agent.py": b"from my_agent.policy import act\n\n\nclass Agent:\n    act = staticmethod(act)\n",
    "my_agent/__init__.py": b"",
    "my_agent/policy.py": b"def act(obs):\n    return 0\n",
    "weights/model.bin": b"\x00\x01",
}
CHALLENGE = {
    "status": "started", "entry_filename": "agent.py", "max_upload_files": 100,
    "max_upload_size_bytes": 1024 * 1024,
    "runtime_options": [{"id": 6, "name": "python", "language": "python", "framework": "none"}],
}
SUBMISSION = {"id": 11, "status": "upload_validated", "last_status_message": "All checks passed.",
              "is_deployable": True, "is_settled": True, "latest_deploy": None}


class _Response:
    def __init__(self, status_code, body, content=b""):
        self.status_code, self._body, self.content, self.text = status_code, body, content, ""

    def json(self):
        return self._body

    def iter_content(self, chunk_size=1):
        yield self.content


class Server:
    """What the platform answers, and every request it got."""

    def __init__(self, bundle=(200, {"message": "File operation successful"}), **challenge):
        self.calls, self.bundle, self.challenge = [], bundle, {**CHALLENGE, **challenge}

    def __call__(self, method, url, **kwargs):
        path = url.split("/api", 1)[1]
        self.calls.append((method, path, kwargs))
        if path == "/challenges/4":
            return _Response(200, self.challenge)
        if (method, path) == ("POST", "/submissions/challenge/4"):
            return _Response(201, {"submission_id": 11, "status": "created"})
        if path.endswith("/bundle"):
            return _Response(*self.bundle)
        if path == "/submissions/submission/11":
            return _Response(200, SUBMISSION)
        if path.endswith("/deploy"):
            return _Response(202, {"message": "queued"})
        return _Response(200, {"content": "x = 1\n", "files": []}, content=b"\x00\x01")

    @property
    def routes(self):
        return [(method, path) for method, path, _kwargs in self.calls]

    def sent(self, route):
        return next(kwargs for _method, path, kwargs in self.calls if path.endswith(route))


def _client(server):
    client = mlarena.connect(api_key="mlk_user_abcd1234_deadbeef0000", base_url="https://example.com")
    client._request = server
    return client


def _write(root, files):
    for path, content in files.items():
        target = os.path.join(str(root), *path.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as fh:
            fh.write(content)


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "my_bot"
    _write(root, FILES)
    return root


def _entries(archive: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        return {name: z.read(name) for name in z.namelist()}


# --- submit(folder=…) -------------------------------------------------------


def test_submit_sends_the_folder_in_one_request(folder):
    _write(folder, {"__pycache__/agent.cpython-312.pyc": b"", ".git/HEAD": b"ref"})
    server = Server()

    out = _client(server).submit(4, folder=str(folder))

    assert out == {"submission_id": 11, "deploy": {"message": "queued"}}
    assert server.routes == [
        ("GET", "/challenges/4"),
        ("POST", "/submissions/challenge/4"),
        ("PUT", "/submissions/challenge/4/11/bundle"),
        ("GET", "/submissions/submission/11"),
        ("PUT", "/submissions/challenge/4/11/deploy"),
    ]
    name, archive = server.sent("/bundle")["files"]["archive"]
    assert name.endswith(".zip")
    assert _entries(archive) == FILES  # the housekeeping files stay home
    # Named after the folder, as files are after the first one.
    assert server.sent("/submissions/challenge/4")["json"]["submission_name"] == "my_bot"


@pytest.mark.parametrize("given", [".", "../my_bot/", "./"])
def test_the_name_is_the_folders_however_it_is_written(folder, monkeypatch, given):
    monkeypatch.chdir(folder)
    server = Server()

    _client(server).submit(4, folder=given, deploy=False)

    assert server.sent("/submissions/challenge/4")["json"]["submission_name"] == "my_bot"


def test_a_long_folder_name_is_cut_to_a_submissions_name(tmp_path):
    """The server takes 40 characters: a name nobody typed is never refused."""
    folder = tmp_path / ("reinforcement_learning_lunar_lander_" + "final_" * 3)
    _write(folder, FILES)
    server = Server()

    _client(server).submit(4, folder=folder, deploy=False)

    name = server.sent("/submissions/challenge/4")["json"]["submission_name"]
    assert name == "reinforcement_learning_lunar_lander_fina"


def test_a_path_object_is_a_folder_and_a_name_given_is_kept(folder):
    server = Server()

    _client(server).submit(4, folder=folder, submission_name="v2", deploy=False)

    assert server.sent("/submissions/challenge/4")["json"]["submission_name"] == "v2"
    assert _entries(server.sent("/bundle")["files"]["archive"][1]) == FILES


@pytest.mark.parametrize("given", [
    {}, {"files": ["agent.py"], "folder": "."}, {"agent": Server, "folder": "."},
])
def test_exactly_one_of_agent_files_and_folder(given):
    server = Server()
    with pytest.raises(SubmissionError, match="folder="):
        _client(server).submit(4, **given)
    assert server.calls == []


def _no_agent(root):
    os.unlink(root / "agent.py")


def _agent_one_level_down(root):
    os.rename(root / "agent.py", root / "my_agent" / "agent.py")


def _a_link(root):
    os.symlink(root / "agent.py", root / "my_agent" / "linked.py")


@pytest.mark.parametrize("change, challenge, says", [
    (_no_agent, {}, "agent.py"),
    (_agent_one_level_down, {}, "agent.py"),
    (_a_link, {}, "symbolic link"),
    (None, {"max_upload_files": 3}, "at most 3 file"),
    (None, {"max_upload_size_bytes": 64}, "at most 64 bytes"),
    (None, {"entry_filename": "submission.csv"}, "submission.csv"),
])
def test_what_the_server_would_refuse_is_refused_before_the_create(folder, change, challenge, says):
    if change is not None:
        change(folder)
    server = Server(**challenge)

    with pytest.raises(MLArenaError, match=says):
        _client(server).submit(4, folder=str(folder))

    assert ("POST", "/submissions/challenge/4") not in server.routes


@pytest.mark.parametrize("given", ["missing", "my_bot/agent.py", "my_bot.zip"])
def test_folder_takes_a_directory(folder, given):
    (folder.parent / "my_bot.zip").write_bytes(b"PK")
    server = Server()

    with pytest.raises(SubmissionError, match="directory"):
        _client(server).submit(4, folder=str(folder.parent / given))

    assert ("POST", "/submissions/challenge/4") not in server.routes


def test_a_refused_archive_names_the_submission_it_leaves(folder):
    server = Server(bundle=(400, {"error": "The folder holds no agent.py at its root."}))

    with pytest.raises(SubmissionError, match="no agent.py at its root") as raised:
        _client(server).submit(4, folder=str(folder))

    assert raised.value.submission_id == 11
    assert "delete_submission(4, 11)" in str(raised.value)
    assert not any(path.endswith("/deploy") for _method, path in server.routes)


# --- upload_submission_bundle -----------------------------------------------


def test_upload_a_folder_or_an_archive_made_elsewhere(folder, tmp_path):
    server = Server()
    client = _client(server)

    assert client.upload_submission_bundle(4, 11, str(folder)) == {"message": "File operation successful"}
    assert _entries(server.sent("/bundle")["files"]["archive"][1]) == FILES

    server.calls.clear()
    (tmp_path / "bot.tar.gz").write_bytes(b"as it is")
    client.upload_submission_bundle(4, 11, str(tmp_path / "bot.tar.gz"))
    assert server.sent("/bundle")["files"]["archive"] == ("bot.tar.gz", b"as it is")


@pytest.mark.parametrize("status, error", [
    (400, SubmissionError), (409, SubmissionError), (404, SubmissionNotFoundError),
])
def test_a_refused_upload_says_why(folder, status, error):
    server = Server(bundle=(status, {"error": "the server's sentence"}))

    with pytest.raises(error, match="the server's sentence"):
        _client(server).upload_submission_bundle(4, 11, str(folder))


# --- a file is named by its path --------------------------------------------


def test_a_path_keeps_its_slashes_in_the_url(tmp_path):
    server = Server()
    client = _client(server)
    path, quoted = "my agent/policy #1.py", "my%20agent/policy%20%231.py"

    assert client.get_submission_file_content(4, 11, path) == "x = 1\n"
    assert client.download_submission_file(4, 11, path, str(tmp_path)) == str(tmp_path / "policy #1.py")

    assert server.routes == [
        ("GET", f"/submissions/challenge/4/11/file/{quoted}/content"),
        ("GET", f"/submissions/challenge/4/11/file/{quoted}"),
    ]
    assert (tmp_path / "policy #1.py").read_bytes() == b"\x00\x01"


def test_a_file_of_a_folder_is_written_and_deleted_by_its_path():
    server = Server()
    client = _client(server)

    client.update_submission_file_content(4, 11, "my_agent/policy.py", "x = 2\n")
    client.delete_submission_file(4, 11, "my_agent/policy.py")

    assert server.calls[0][2]["files"]["file"][0] == "my_agent/policy.py"
    assert server.calls[1][2]["data"] == {"delete_file": "my_agent/policy.py"}
