"""Shared helpers for the festival-platform Lambda functions."""

import base64
import json
import logging
import os
import re
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config

logger = logging.getLogger()
logger.setLevel(logging.INFO)

CRITERIA = ("story", "direction", "craft", "impact")
MIN_SCORE, MAX_SCORE = 1, 10
ALLOWED_EXTENSIONS = (".mp4", ".mov", ".mkv")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SUBMISSION_PARTITION = "SUBMISSION"
SCORE_PARTITION = "SCORE"
GSI_NAME = "gsi1"

STATUS_PENDING = "PENDING_UPLOAD"
STATUS_RECEIVED = "RECEIVED"


class ValidationError(ValueError):
    """Raised when a request payload fails validation."""


# --------------------------------------------------------------------------
# AWS clients (cached across warm invocations)
# --------------------------------------------------------------------------
_clients = {}


def reset_clients():
    """Drop cached clients. Used by tests."""
    _clients.clear()


def table():
    if "table" not in _clients:
        _clients["table"] = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _clients["table"]


def s3():
    if "s3" not in _clients:
        # SigV4 + virtual-hosted addressing keeps presigned URLs on the bucket's
        # regional endpoint, which avoids browser-hostile redirects (CORS).
        cfg = Config(signature_version="s3v4", s3={"addressing_style": "virtual"})
        _clients["s3"] = boto3.client("s3", config=cfg)
    return _clients["s3"]


def ses():
    if "ses" not in _clients:
        _clients["ses"] = boto3.client("sesv2")
    return _clients["ses"]


# --------------------------------------------------------------------------
# Request / response helpers
# --------------------------------------------------------------------------
def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json_default(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    raise TypeError(f"Cannot serialise {type(value).__name__}")


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, default=_json_default),
    }


def parse_json_body(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError("Request body must be valid JSON.") from exc
    if not isinstance(data, dict):
        raise ValidationError("Request body must be a JSON object.")
    return data


def get_claims(event):
    return (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )


def get_groups(claims):
    """Cognito groups arrive as a list or as a string like "[admin judge]"."""
    raw = claims.get("cognito:groups", "")
    if isinstance(raw, list):
        return {str(g) for g in raw if g}
    return {g for g in re.split(r"[,\s]+", str(raw).strip("[] ")) if g}


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def _text(body, field, label, min_len, max_len):
    value = body.get(field)
    if not isinstance(value, str):
        raise ValidationError(f"{label} is required.")
    value = value.strip()
    if not min_len <= len(value) <= max_len:
        raise ValidationError(f"{label} must be {min_len}-{max_len} characters.")
    return value


def validate_submission(body, categories, max_upload_mb):
    # Honeypot: real users never see or fill this field.
    if body.get("website"):
        raise ValidationError("Invalid submission.")

    team_name = _text(body, "teamName", "Team name", 2, 80)
    film_title = _text(body, "filmTitle", "Film title", 1, 100)

    email = _text(body, "email", "Email", 5, 120).lower()
    if not EMAIL_RE.match(email):
        raise ValidationError("Email address looks invalid.")

    category = body.get("category")
    if category not in categories:
        raise ValidationError("Category must be one of: " + ", ".join(categories) + ".")

    try:
        team_size = int(body.get("teamSize"))
    except (TypeError, ValueError):
        raise ValidationError("Team size must be a whole number.") from None
    if not 1 <= team_size <= 20:
        raise ValidationError("Team size must be between 1 and 20.")

    file_name = _text(body, "fileName", "File name", 3, 150)
    if not file_name.lower().endswith(ALLOWED_EXTENSIONS):
        raise ValidationError("Video must be " + ", ".join(ALLOWED_EXTENSIONS) + ".")

    return {
        "teamName": team_name,
        "filmTitle": film_title,
        "email": email,
        "category": category,
        "teamSize": team_size,
        "safeFileName": re.sub(r"[^A-Za-z0-9._-]", "_", file_name)[-100:],
        "maxBytes": int(max_upload_mb) * 1024 * 1024,
    }


def validate_scores(body):
    scores = body.get("scores")
    if not isinstance(scores, dict):
        raise ValidationError("scores must be an object.")
    clean = {}
    for criterion in CRITERIA:
        value = scores.get(criterion)
        if isinstance(value, bool) or not isinstance(value, int) or not (
            MIN_SCORE <= value <= MAX_SCORE
        ):
            raise ValidationError(
                f"{criterion} must be a whole number between {MIN_SCORE} and {MAX_SCORE}."
            )
        clean[criterion] = value
    comment = str(body.get("comment") or "").strip()[:500]
    return clean, comment


# --------------------------------------------------------------------------
# Data access and scoring
# --------------------------------------------------------------------------
def query_all(**kwargs):
    """Run a DynamoDB query and follow pagination."""
    items = []
    while True:
        result = table().query(**kwargs)
        items.extend(result["Items"])
        if "LastEvaluatedKey" not in result:
            return items
        kwargs["ExclusiveStartKey"] = result["LastEvaluatedKey"]


def list_partition(partition):
    return query_all(
        IndexName=GSI_NAME, KeyConditionExpression=Key("gsi1pk").eq(partition)
    )


def build_leaderboard(submissions, score_items):
    """Average each criterion across judges, then average the criteria."""
    by_submission = {}
    for item in score_items:
        by_submission.setdefault(item["submissionId"], []).append(item)

    rows = []
    for sub in submissions:
        judged = by_submission.get(sub["submissionId"], [])
        row = {
            "submissionId": sub["submissionId"],
            "teamName": sub["teamName"],
            "filmTitle": sub["filmTitle"],
            "category": sub["category"],
            "judgeCount": len(judged),
        }
        if judged:
            per_criterion = {
                c: round(sum(int(j[c]) for j in judged) / len(judged), 2)
                for c in CRITERIA
            }
            row["criteria"] = per_criterion
            row["average"] = round(sum(per_criterion.values()) / len(CRITERIA), 2)
        else:
            row["criteria"] = {c: None for c in CRITERIA}
            row["average"] = None
        rows.append(row)

    rows.sort(
        key=lambda r: (
            r["average"] is None,
            -(r["average"] or 0),
            -r["judgeCount"],
            r["filmTitle"].lower(),
        )
    )
    for rank, row in enumerate(rows, start=1):
        row["rank"] = rank
    return rows
