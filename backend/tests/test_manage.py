import json

import pytest

import common
import manage
import on_upload
import submit
from conftest import VALID_SUBMISSION, api_event


def make_received(title, team="Team"):
    body = {**VALID_SUBMISSION, "filmTitle": title, "teamName": team}
    result = json.loads(submit.handler(api_event("POST /submissions", body), None)["body"])
    sid = result["submissionId"]
    key = common.table().get_item(Key={"PK": f"SUB#{sid}", "SK": "META"})["Item"]["s3Key"]
    on_upload.handler({"Records": [{"s3": {"object": {"key": key, "size": 10}}}]}, None)
    return sid


def score(sid, judge, values, groups=("judge",)):
    scores = dict(zip(common.CRITERIA, values))
    return manage.handler(
        api_event("POST /scores", {"submissionId": sid, "scores": scores},
                  groups=list(groups), sub=judge, email=f"{judge}@example.com"),
        None,
    )


def test_requests_without_a_role_are_forbidden(aws):
    assert manage.handler(api_event("GET /submissions", groups=[]), None)["statusCode"] == 403
    assert manage.handler(api_event("GET /submissions"), None)["statusCode"] == 403


def test_judges_get_blind_view_of_received_films_only(aws):
    received = make_received("Received Film", team="Secret Team")
    submit.handler(api_event("POST /submissions", VALID_SUBMISSION), None)  # stays pending

    result = manage.handler(api_event("GET /submissions", groups=["judge"]), None)
    rows = json.loads(result["body"])["submissions"]

    assert [r["submissionId"] for r in rows] == [received]
    assert "teamName" not in rows[0] and "email" not in rows[0]


def test_admin_sees_everything_including_pending(aws):
    make_received("Received Film", team="Secret Team")
    submit.handler(api_event("POST /submissions", VALID_SUBMISSION), None)

    result = manage.handler(api_event("GET /submissions", groups=["admin"]), None)
    rows = json.loads(result["body"])["submissions"]

    assert len(rows) == 2
    assert {"teamName", "email"} <= set(rows[0])


def test_score_validation(aws):
    sid = make_received("Film")
    assert score(sid, "j1", (11, 5, 5, 5))["statusCode"] == 400
    assert score(sid, "j1", (0, 5, 5, 5))["statusCode"] == 400
    assert score("missing", "j1", (5, 5, 5, 5))["statusCode"] == 404


def test_judge_can_revise_their_score(aws):
    sid = make_received("Film")
    score(sid, "j1", (3, 3, 3, 3))
    score(sid, "j1", (9, 9, 9, 9))

    rows = json.loads(manage.handler(api_event("GET /leaderboard", groups=["admin"]), None)["body"])["rows"]
    assert rows[0]["judgeCount"] == 1
    assert rows[0]["average"] == 9


def test_leaderboard_averages_across_judges_and_ranks(aws):
    strong = make_received("Strong")
    weak = make_received("Weak")
    unjudged = make_received("Unjudged")
    score(strong, "j1", (10, 8, 8, 10))
    score(strong, "j2", (8, 8, 8, 8))
    score(weak, "j1", (4, 4, 4, 4))

    rows = json.loads(manage.handler(api_event("GET /leaderboard", groups=["admin"]), None)["body"])["rows"]

    assert [r["filmTitle"] for r in rows] == ["Strong", "Weak", "Unjudged"]
    assert rows[0]["average"] == 8.5 and rows[0]["judgeCount"] == 2
    assert rows[0]["rank"] == 1
    assert rows[2]["average"] is None


def test_leaderboard_is_admin_only(aws):
    result = manage.handler(api_event("GET /leaderboard", groups=["judge"]), None)
    assert result["statusCode"] == 403


def test_video_url_for_received_submission(aws):
    sid = make_received("Film")
    result = manage.handler(
        api_event("GET /submissions/{id}/video", groups=["judge"], path_params={"id": sid}), None
    )
    assert result["statusCode"] == 200
    assert "X-Amz-Signature" in json.loads(result["body"])["url"]


def test_video_url_for_unknown_submission_is_404(aws):
    result = manage.handler(
        api_event("GET /submissions/{id}/video", groups=["judge"], path_params={"id": "nope"}), None
    )
    assert result["statusCode"] == 404


@pytest.mark.parametrize("raw,expected", [
    ("[admin judge]", {"admin", "judge"}),
    ("judge", {"judge"}),
    ("", set()),
    (["admin"], {"admin"}),
])
def test_group_claim_parsing(raw, expected):
    assert common.get_groups({"cognito:groups": raw}) == expected
