"""Offline tests for Settings › LMS links (docs/lti.md §7 in the platform
repository): `course_lti_links`, `retry_lti_grades` and `delete_lti_link`,
one route each.

Same harness as the other suites: `MLArenaClient._request` is replaced by a
recorder.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import mlarena
from mlarena.exceptions import MLArenaError, NotFoundError

API_KEY = "mlk_author_abcd1234_deadbeef0000"
BASE = "https://example.com"

LINKS = [{
    "link_key": "k3y", "platform": {"id": 1, "name": "SCAI Moodle"},
    "platform_context_title": "ML 101", "resource_link_title": "Week 1", "course_id": 18,
    "challenge": None, "is_bound": True, "is_graded": False, "grade_to_pass": None, "learner_count": 24,
    "grade_counts": {"waiting": 3, "pending": 0, "sent": 40, "failed": 1},
    "failures": [{"challenge": {"id": 40, "name": "House prices"}, "username": "ann",
                  "last_error": "Score: HTTP 404 from the platform",
                  "last_error_at_ts": "2026-12-02T10:00:00Z"}],
    "instructors_not_staff": [{"user_id": 7, "username": "tina",
                               "last_launch_at_ts": "2026-12-02T09:00:00Z"}],
}]


class FakeResponse:
    def __init__(self, status_code=200, json_data=None):
        self.status_code = status_code
        self._json = json_data
        self.text = "" if json_data is None else str(json_data)
        self.content = b""

    def json(self):
        if self._json is None:
            raise ValueError("no JSON body")
        return self._json


def make_client(status, body):
    client = mlarena.connect(base_url=BASE, api_key=API_KEY)
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url.split("/api", 1)[-1], kwargs))
        return FakeResponse(status, body)

    client._request = request
    return client, calls


def test_course_lti_links_reads_the_links():
    client, calls = make_client(200, LINKS)
    assert client.course_lti_links(18) == LINKS
    method, path, kwargs = calls[-1]
    assert (method, path) == ("GET", "/teacher/course/18/lti-links")
    assert kwargs["headers"]["Authorization"] == f"Bearer {API_KEY}"


def test_retry_lti_grades_posts_to_the_link():
    client, calls = make_client(200, {"retried": 1})
    assert client.retry_lti_grades(18, "k3y") == {"retried": 1}
    assert calls[-1][:2] == ("POST", "/teacher/course/18/lti-links/k3y/grades/retry")


def test_a_link_of_another_course_is_not_found():
    client, _ = make_client(404, {"error": "No such LMS link in this course"})
    with pytest.raises(NotFoundError):
        client.retry_lti_grades(18, "other")


def test_delete_lti_link_deletes_the_link():
    client, calls = make_client(200, {"message": "LMS link removed"})
    assert client.delete_lti_link(18, "k3y") == {"message": "LMS link removed"}
    assert calls[-1][:2] == ("DELETE", "/teacher/course/18/lti-links/k3y")


def test_an_opened_link_is_not_deleted():
    client, _ = make_client(409, {"error": "This activity has been opened on its platform"})
    with pytest.raises(MLArenaError) as raised:
        client.delete_lti_link(18, "k3y")
    assert "opened on its platform" in str(raised.value)
