"""Authenticated API for judges and admins.

Routes (all behind the Cognito JWT authorizer):
  GET  /submissions              judges + admins
  GET  /submissions/{id}/video   judges + admins (15-minute presigned URL)
  POST /scores                   judges + admins
  GET  /leaderboard              admins only

Judging is blind: judges never see team names or contact details.
"""

import os

import common

ADMIN, JUDGE = "admin", "judge"


def _submission_view(item, is_admin, judged_ids, judge_counts):
    view = {
        "submissionId": item["submissionId"],
        "filmTitle": item["filmTitle"],
        "category": item["category"],
        "status": item["status"],
        "createdAt": item["createdAt"],
        "scoredByMe": item["submissionId"] in judged_ids,
    }
    if is_admin:
        view.update(
            teamName=item["teamName"],
            email=item["email"],
            teamSize=item["teamSize"],
            judgeCount=judge_counts.get(item["submissionId"], 0),
        )
    return view


def list_submissions(claims, groups):
    is_admin = ADMIN in groups
    submissions = common.list_partition(common.SUBMISSION_PARTITION)
    if not is_admin:
        submissions = [s for s in submissions if s["status"] == common.STATUS_RECEIVED]

    scores = common.list_partition(common.SCORE_PARTITION)
    judged_ids = {s["submissionId"] for s in scores if s["judgeId"] == claims.get("sub")}
    judge_counts = {}
    for score in scores:
        judge_counts[score["submissionId"]] = judge_counts.get(score["submissionId"], 0) + 1

    submissions.sort(key=lambda s: s["createdAt"])
    return common.response(
        200,
        {"submissions": [_submission_view(s, is_admin, judged_ids, judge_counts) for s in submissions]},
    )


def _get_received(submission_id):
    result = common.table().get_item(Key={"PK": f"SUB#{submission_id}", "SK": "META"})
    item = result.get("Item")
    if not item or item["status"] != common.STATUS_RECEIVED:
        return None
    return item


def video_url(submission_id):
    item = _get_received(submission_id)
    if not item:
        return common.response(404, {"error": "Submission not found."})
    url = common.s3().generate_presigned_url(
        "get_object",
        Params={"Bucket": os.environ["UPLOAD_BUCKET"], "Key": item["s3Key"]},
        ExpiresIn=900,
    )
    return common.response(200, {"url": url})


def submit_score(event, claims):
    try:
        body = common.parse_json_body(event)
        scores, comment = common.validate_scores(body)
    except common.ValidationError as exc:
        return common.response(400, {"error": str(exc)})

    submission_id = str(body.get("submissionId", ""))
    if not _get_received(submission_id):
        return common.response(404, {"error": "Submission not found."})

    judge_id = claims.get("sub")
    common.table().put_item(
        Item={
            "PK": f"SUB#{submission_id}",
            "SK": f"SCORE#{judge_id}",
            "gsi1pk": common.SCORE_PARTITION,
            "gsi1sk": f"{submission_id}#{judge_id}",
            "submissionId": submission_id,
            "judgeId": judge_id,
            "judgeEmail": claims.get("email", ""),
            "comment": comment,
            "updatedAt": common.utc_now(),
            **scores,
        }
    )
    common.logger.info("score saved submission=%s judge=%s", submission_id, judge_id)
    return common.response(200, {"ok": True})


def leaderboard():
    submissions = [
        s
        for s in common.list_partition(common.SUBMISSION_PARTITION)
        if s["status"] == common.STATUS_RECEIVED
    ]
    scores = common.list_partition(common.SCORE_PARTITION)
    return common.response(
        200, {"criteria": list(common.CRITERIA), "rows": common.build_leaderboard(submissions, scores)}
    )


def handler(event, context):
    claims = common.get_claims(event)
    groups = common.get_groups(claims)
    if not groups & {ADMIN, JUDGE}:
        return common.response(403, {"error": "Judge or admin access required."})

    route = event.get("routeKey")
    if route == "GET /submissions":
        return list_submissions(claims, groups)
    if route == "GET /submissions/{id}/video":
        return video_url(event.get("pathParameters", {}).get("id", ""))
    if route == "POST /scores":
        return submit_score(event, claims)
    if route == "GET /leaderboard":
        if ADMIN not in groups:
            return common.response(403, {"error": "Admin access required."})
        return leaderboard()
    return common.response(404, {"error": "Not found."})
