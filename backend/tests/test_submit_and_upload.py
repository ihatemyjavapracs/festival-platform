import json

import boto3
import pytest

import common
import on_upload
import submit
from conftest import BUCKET, VALID_SUBMISSION, api_event


def post(body):
    return submit.handler(api_event("POST /submissions", body), None)


def test_valid_submission_creates_pending_item_and_presigned_post(aws):
    result = post(VALID_SUBMISSION)
    assert result["statusCode"] == 201
    payload = json.loads(result["body"])

    item = common.table().get_item(
        Key={"PK": f"SUB#{payload['submissionId']}", "SK": "META"}
    )["Item"]
    assert item["status"] == "PENDING_UPLOAD"
    assert item["email"] == "team@example.com"  # normalised to lowercase
    assert item["s3Key"].startswith(f"uploads/{payload['submissionId']}/")
    assert " " not in item["s3Key"]  # filename sanitised

    assert payload["upload"]["url"]
    assert "key" in payload["upload"]["fields"]


@pytest.mark.parametrize(
    "change, message",
    [
        ({"teamName": ""}, "Team name"),
        ({"email": "not-an-email"}, "Email"),
        ({"category": "Music Video"}, "Category"),
        ({"teamSize": 0}, "Team size"),
        ({"teamSize": "abc"}, "Team size"),
        ({"fileName": "movie.exe"}, "Video must be"),
    ],
)
def test_invalid_submissions_are_rejected(aws, change, message):
    result = post({**VALID_SUBMISSION, **change})
    assert result["statusCode"] == 400
    assert message in json.loads(result["body"])["error"]


def test_honeypot_field_rejects_bots(aws):
    result = post({**VALID_SUBMISSION, "website": "http://spam.example"})
    assert result["statusCode"] == 400


def test_bad_json_body_is_rejected(aws):
    event = api_event("POST /submissions")
    event["body"] = "{not json"
    assert submit.handler(event, None)["statusCode"] == 400


def s3_event(key, size=1234):
    return {"Records": [{"s3": {"object": {"key": key, "size": size}}}]}


def test_upload_marks_submission_received(aws):
    payload = json.loads(post(VALID_SUBMISSION)["body"])
    key = common.table().get_item(
        Key={"PK": f"SUB#{payload['submissionId']}", "SK": "META"}
    )["Item"]["s3Key"]

    on_upload.handler(s3_event(key), None)

    item = common.table().get_item(
        Key={"PK": f"SUB#{payload['submissionId']}", "SK": "META"}
    )["Item"]
    assert item["status"] == "RECEIVED"
    assert item["sizeBytes"] == 1234


def test_upload_for_unknown_submission_is_ignored(aws):
    on_upload.handler(s3_event("uploads/doesnotexist/film.mp4"), None)  # must not raise


def test_upload_with_unexpected_key_is_ignored(aws):
    on_upload.handler(s3_event("other/place.mp4"), None)  # must not raise


def test_confirmation_email_is_sent_when_enabled(aws, monkeypatch):
    sent = []

    class FakeSes:
        def send_email(self, **kwargs):
            sent.append(kwargs)

    monkeypatch.setenv("ENABLE_EMAIL", "true")
    common._clients["ses"] = FakeSes()

    payload = json.loads(post(VALID_SUBMISSION)["body"])
    key = common.table().get_item(
        Key={"PK": f"SUB#{payload['submissionId']}", "SK": "META"}
    )["Item"]["s3Key"]
    on_upload.handler(s3_event(key), None)

    assert len(sent) == 1
    assert sent[0]["Destination"]["ToAddresses"] == ["team@example.com"]


def test_email_failure_does_not_undo_receipt(aws, monkeypatch):
    class BrokenSes:
        def send_email(self, **kwargs):
            raise RuntimeError("SES sandbox")

    monkeypatch.setenv("ENABLE_EMAIL", "true")
    common._clients["ses"] = BrokenSes()

    payload = json.loads(post(VALID_SUBMISSION)["body"])
    key = common.table().get_item(
        Key={"PK": f"SUB#{payload['submissionId']}", "SK": "META"}
    )["Item"]["s3Key"]
    on_upload.handler(s3_event(key), None)

    item = common.table().get_item(
        Key={"PK": f"SUB#{payload['submissionId']}", "SK": "META"}
    )["Item"]
    assert item["status"] == "RECEIVED"
