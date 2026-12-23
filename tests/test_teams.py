"""Team, `me()` and ranking wire tests.

The twelve `/api/teams/...` routes had no SDK method at all (the console was
the only client), and the two ranking reads renamed or unwrapped what the
backend serves. These pin the route, the verb, the payload keys and the
bearer header for each of them, with the same fake transport the other
suites use: the client's single HTTP chokepoint (`MLArenaClient._request`)
is replaced by a recorder.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import mlarena
import pytest

from mlarena.exceptions import MLArenaError, NotFoundError, PermissionDeniedError


_NO_BODY = object()


class FakeResponse:
    # `None` is a body the server sends (`null`), so "no body" is a sentinel.
    def __init__(self, status_code=200, json_data=_NO_BODY):
        self.status_code = status_code
        self._json = {} if json_data is _NO_BODY else json_data
        self.text = ""

    def json(self):
        return self._json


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


TEAM = {
    "id": 3,
    "challenge_id": 4,
    "name": "Team A",
    "created_at_ts": "2026-09-01T10:00:00Z",
    "members": [
        {"id": 9, "user_id": 2, "username": "leader", "avatar_key": None,
         "role": "leader"},
    ],
    "my_role": "leader",
}

INVITATION = {
    "id": 5, "team_id": 3, "team_name": "Team A",
    "challenge_id": 4, "challenge_name": "Titanic", "challenge_slug": "titanic", "course_id": None,
    "user_id": 7, "username": "invitee",
    "sender_id": 2, "sender_username": "leader",
    "status": "pending", "created_at_ts": "2026-09-01T10:05:00Z",
}


# --------------------------------------------------------------------------- #
# Teams — routes, verbs and payload keys
# --------------------------------------------------------------------------- #


def test_challenge_team_route():
    c, rec = make_client(lambda *_: (200, TEAM))
    assert c.challenge_team(4) == TEAM
    assert rec.last["method"] == "GET"
    assert rec.last["path"] == "/teams/challenge/4/team"


def test_challenge_team_is_none_when_you_are_on_no_team():
    """4.1.0: the route answers 200 `null` when you have no team (it was a
    404 raised as ChallengeNotFoundError); the method returns None."""
    c, rec = make_client(lambda *_: (200, None))
    assert c.challenge_team(4) is None
    assert rec.last["path"] == "/teams/challenge/4/team"


def test_challenge_team_404_is_a_challenge_you_cannot_see():
    from mlarena.exceptions import ChallengeNotFoundError
    c, _ = make_client(lambda *_: (404, {"error": "Challenge not found"}))
    try:
        c.challenge_team(4)
        raise AssertionError("expected ChallengeNotFoundError")
    except ChallengeNotFoundError as exc:
        assert exc.status_code == 404


def test_my_role_is_served_not_derived():
    """The caller's role comes off the payload — nothing here scans
    `members` for it."""
    c, _ = make_client(lambda *_: (200, TEAM))
    assert c.challenge_team(4)["my_role"] == "leader"


def test_create_team_route_and_body():
    c, rec = make_client(lambda *_: (201, TEAM))
    assert c.create_team(4, "Team A") == TEAM
    assert rec.last["method"] == "POST"
    assert rec.last["path"] == "/teams/challenge/4/team"
    assert rec.last["json"] == {"name": "Team A"}


def test_update_team_route_and_body():
    c, rec = make_client(lambda *_: (200, TEAM))
    c.update_team(3, "Team B")
    assert rec.last["method"] == "PUT"
    assert rec.last["path"] == "/teams/3"
    assert rec.last["json"] == {"name": "Team B"}


def test_delete_team_route():
    c, rec = make_client(lambda *_: (200, {"message": "Team deleted successfully"}))
    c.delete_team(3)
    assert (rec.last["method"], rec.last["path"]) == ("DELETE", "/teams/3")


def test_leave_team_route():
    c, rec = make_client(lambda *_: (200, {"message": "Successfully left team"}))
    c.leave_team(3)
    assert (rec.last["method"], rec.last["path"]) == ("POST", "/teams/3/leave")


def test_remove_team_member_takes_the_membership_row_id():
    c, rec = make_client(lambda *_: (200, {"message": "Member removed successfully"}))
    member = TEAM["members"][0]
    c.remove_team_member(3, member["id"])
    assert (rec.last["method"], rec.last["path"]) == ("DELETE", "/teams/3/members/9")


def test_search_teams_sends_both_query_keys():
    c, rec = make_client(lambda *_: (200, {"users": []}))
    c.search_teams(4, "ali")
    assert rec.last["method"] == "GET"
    assert rec.last["path"] == "/teams/search"
    assert rec.last["params"] == {"q": "ali", "challenge_id": 4}


def test_search_teams_rows_carry_the_column_names():
    rows = {"users": [{"id": 7, "username": "alice", "avatar_key": "bottts:x"}]}
    c, _ = make_client(lambda *_: (200, rows))
    assert c.search_teams(4, "ali") == rows


def test_invite_to_team_route_and_body():
    c, rec = make_client(lambda *_: (201, INVITATION))
    assert c.invite_to_team(3, 7) == INVITATION
    assert rec.last["method"] == "POST"
    assert rec.last["path"] == "/teams/3/invitations"
    assert rec.last["json"] == {"user_id": 7}


def test_pending_invitations_route():
    c, rec = make_client(lambda *_: (200, [INVITATION]))
    assert c.pending_invitations(3) == [INVITATION]
    assert rec.last["path"] == "/teams/3/invitations/pending"


def test_received_invitations_route():
    c, rec = make_client(lambda *_: (200, [INVITATION]))
    assert c.received_invitations() == [INVITATION]
    assert rec.last["path"] == "/teams/invitations/received"
    assert rec.last["params"] == {}


def test_received_invitations_filters_on_a_challenge():
    """4.30.0: `challenge_id` keeps the invitations to a team of that
    challenge (`?challenge_id=`); each row names its team's challenge."""
    c, rec = make_client(lambda *_: (200, [INVITATION]))
    rows = c.received_invitations(challenge_id=4)
    assert rec.last["path"] == "/teams/invitations/received"
    assert rec.last["params"] == {"challenge_id": 4}
    assert rows[0]["challenge_slug"] == "titanic"


def test_public_stats_is_gone():
    """4.30.0: `GET /api/public/stats/` was removed; so is the method."""
    c, _ = make_client()
    assert not hasattr(c, "public_stats")


def test_respond_to_invitation_route_and_body():
    settled = {**INVITATION, "status": "accepted"}
    c, rec = make_client(lambda *_: (200, settled))
    assert c.respond_to_invitation(5, True)["status"] == "accepted"
    assert rec.last["method"] == "POST"
    assert rec.last["path"] == "/teams/invitations/5/respond"
    assert rec.last["json"] == {"accept": True}


def test_respond_to_invitation_quota_409_carries_the_numbers():
    body = {
        "error": "Joining this team would exceed the challenge's "
                 "active-submission limit",
        "combined_active": 4, "max_active_submissions": 3, "excess": 1,
    }
    c, _ = make_client(lambda *_: (409, body))
    try:
        c.respond_to_invitation(5, True)
        raise AssertionError("expected MLArenaError")
    except MLArenaError as exc:
        assert exc.status_code == 409
        assert exc.body["combined_active"] == 4
        assert exc.body["max_active_submissions"] == 3
        assert exc.body["excess"] == 1


def test_cancel_invitation_route():
    c, rec = make_client(lambda *_: (200, {"message": "Invitation cancelled successfully"}))
    c.cancel_invitation(5)
    assert (rec.last["method"], rec.last["path"]) == ("DELETE", "/teams/invitations/5")


def _every_team_call(c):
    return [
        lambda: c.challenge_team(4),
        lambda: c.create_team(4, "T"),
        lambda: c.update_team(3, "T"),
        lambda: c.delete_team(3),
        lambda: c.leave_team(3),
        lambda: c.remove_team_member(3, 9),
        lambda: c.search_teams(4, "a"),
        lambda: c.invite_to_team(3, 7),
        lambda: c.pending_invitations(3),
        lambda: c.received_invitations(),
        lambda: c.respond_to_invitation(5, False),
        lambda: c.cancel_invitation(5),
    ]


def test_every_team_call_sends_the_bearer_token():
    def router(method, path, kwargs):
        if method == "POST" and path.endswith("/team"):
            return (201, TEAM)
        if path.endswith("/invitations") and method == "POST":
            return (201, INVITATION)
        return (200, {"ok": True})

    c, rec = make_client(router)
    for call in _every_team_call(c):
        rec.calls.clear()
        call()
        auth = (rec.last.get("headers") or {}).get("Authorization", "")
        assert auth.startswith("Bearer "), rec.last["path"]


def test_a_team_403_is_a_permission_denied_error():
    c, _ = make_client(lambda *_: (403, {"error": "Only team leaders can delete the team"}))
    try:
        c.delete_team(3)
        raise AssertionError("expected PermissionDeniedError")
    except PermissionDeniedError as exc:
        assert "Only team leaders" in str(exc)


# --------------------------------------------------------------------------- #
# me()
# --------------------------------------------------------------------------- #


# `CurrentUserOut` (`backend/app/auth/routes/_schemas.py`), every key.
ME = {
    "is_authenticated": True, "id": 2, "username": "alice",
    "email": "alice@example.com", "avatar_key": None,
    "is_admin": False,
    "is_human_verified": True, "is_staff": False,
    "can_create_course": True, "max_courses_limit": 10, "active_course_count": 0,
    "github_login": None, "terms_accepted_at_ts": None,
}


def test_me_route_and_shape():
    c, rec = make_client(lambda *_: (200, ME))
    assert c.me() == ME
    assert (rec.last["method"], rec.last["path"]) == ("GET", "/auth/current_user")
    assert (rec.last.get("headers") or {})["Authorization"].startswith("Bearer ")


def test_the_sdk_offers_no_api_key_management():
    """`/api/auth/api_keys` and its rotate are session-only (a bearer key may
    not mint another key), so the client deliberately has no method for
    them — an SDK method would only ever raise 403."""
    c, _ = make_client()
    assert not hasattr(c, "api_keys")
    assert not hasattr(c, "rotate_api_key")


# --------------------------------------------------------------------------- #
# Ranking — served names, no unwrapping
# --------------------------------------------------------------------------- #


RANKING_PAGE = {
    "rankings": [
        {"user_id": 2, "username": "alice", "avatar_key": None, "rank": 1,
         "current_points": 12.5, "medals_gold": 1, "medals_silver": 0,
         "medals_bronze": 2},
    ],
    "metadata": {"total_pages": 3, "current_page": 1, "total_users": 57,
                 "has_next": True, "has_prev": False},
}


def test_global_ranking_keeps_the_metadata_envelope():
    c, rec = make_client(lambda *_: (200, RANKING_PAGE))
    rows = c.global_ranking(search="ali", page=2, per_page=10)
    assert rec.last["params"] == {"page": 2, "per_page": 10, "search": "ali"}
    # With pandas the rows are a DataFrame carrying `metadata` in `.attrs`.
    if hasattr(rows, "attrs"):
        assert rows.attrs["metadata"] == RANKING_PAGE["metadata"]
        assert list(rows["current_points"]) == [12.5]
        assert list(rows["medals_gold"]) == [1]
    else:
        assert rows == RANKING_PAGE["rankings"]


def test_user_global_rank_is_flat():
    flat = {"user_id": 2, "username": "alice", "rank": 1,
            "current_points": 12.5, "percentile": 98.2,
            "medals_gold": 1, "medals_silver": 0, "medals_bronze": 2}
    c, rec = make_client(lambda *_: (200, flat))
    assert c.user_global_rank(2) == flat
    assert rec.last["path"] == "/ranking/user/2"


def test_user_profile_reads_the_public_profile_by_name():
    profile = {"user_id": 2, "username": "Jo Jo", "organized_challenges": [],
               "taught_courses": []}
    c, rec = make_client(lambda *_: (200, profile))
    assert c.user_profile("Jo Jo") == profile
    assert rec.last["path"] == "/users/Jo%20Jo"


def test_organization_reads_the_public_page_by_slug():
    page = {"id": 3, "slug": "sorbonne-universite", "name": "Sorbonne Université",
            "website_url": None, "description": None, "has_logo": False,
            "members": [], "courses": [], "challenges": []}
    c, rec = make_client(lambda *_: (200, page))
    assert c.organization("sorbonne-universite") == page
    assert rec.last["path"] == "/organizations/sorbonne-universite"


def test_organization_of_an_unknown_slug_is_not_found():
    c, _ = make_client(lambda *_: (404, {"error": "Organization not found"}))
    with pytest.raises(NotFoundError):
        c.organization("nobody")


def test_the_sdk_has_no_admin_organization_method():
    # Admin › Organizations is console-only (CLAUDE.md, parity rule).
    c, _ = make_client(lambda *_: (200, {}))
    assert not [n for n in dir(c) if "organization" in n and n != "organization"]


def test_user_profile_of_an_unknown_name_is_not_found():
    c, _ = make_client(lambda *_: (404, {"error": "User not found"}))
    with pytest.raises(NotFoundError):
        c.user_profile("nobody")


# --------------------------------------------------------------------------- #
# data.gouv.fr reuse link (4.7.0)
# --------------------------------------------------------------------------- #


REUSE = {
    "datagouv_reuse_id": "5f1e2d3c4b5a69788796a5b4",
    "title": "Carte des pluies",
    "page_url": "https://www.data.gouv.fr/fr/reuses/carte-des-pluies/",
    "owner_name": "Team A",
    "status": "published",
    "linked_at_ts": "2026-10-29T10:00:00Z",
    "checked_at_ts": "2026-10-29T10:00:00Z",
}


def test_link_datagouv_reuse_route_and_body():
    c, rec = make_client(lambda *_: (200, REUSE))
    assert c.link_datagouv_reuse(3, REUSE["page_url"]) == REUSE
    assert rec.last["method"] == "PUT"
    assert rec.last["path"] == "/teams/3/datagouv_reuse"
    assert rec.last["json"] == {"url": REUSE["page_url"]}
    assert rec.last["headers"]["Authorization"].startswith("Bearer ")


def test_link_datagouv_reuse_409_when_another_team_holds_it():
    body = {"error": "This reuse is already linked by another team"}
    c, _ = make_client(lambda *_: (409, body))
    try:
        c.link_datagouv_reuse(3, REUSE["page_url"])
        raise AssertionError("expected MLArenaError")
    except MLArenaError as exc:
        assert exc.status_code == 409
        assert "another team" in str(exc)


def test_link_datagouv_reuse_403_for_a_non_leader():
    c, _ = make_client(lambda *_: (403, {"error": "Only team leaders can link a reuse"}))
    try:
        c.link_datagouv_reuse(3, REUSE["page_url"])
        raise AssertionError("expected PermissionDeniedError")
    except PermissionDeniedError as exc:
        assert exc.status_code == 403


def test_unlink_datagouv_reuse_route():
    c, rec = make_client(lambda *_: (200, {"message": "Reuse unlinked"}))
    assert c.unlink_datagouv_reuse(3) == {"message": "Reuse unlinked"}
    assert (rec.last["method"], rec.last["path"]) == ("DELETE", "/teams/3/datagouv_reuse")


def test_unlink_datagouv_reuse_403_for_a_non_leader():
    c, _ = make_client(lambda *_: (403, {"error": "Only team leaders can unlink a reuse"}))
    try:
        c.unlink_datagouv_reuse(3)
        raise AssertionError("expected PermissionDeniedError")
    except PermissionDeniedError as exc:
        assert exc.status_code == 403
