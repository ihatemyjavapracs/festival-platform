"""POST /submissions - public endpoint that registers a film and returns a
short-lived presigned POST so the browser can upload the video straight to S3."""

import os
import uuid

import common


def _categories():
    raw = os.environ.get("CATEGORIES", "Short Film")
    return [c.strip() for c in raw.split(",") if c.strip()]


def handler(event, context):
    try:
        body = common.parse_json_body(event)
        data = common.validate_submission(
            body, _categories(), os.environ.get("MAX_UPLOAD_MB", "500")
        )
    except common.ValidationError as exc:
        return common.response(400, {"error": str(exc)})

    submission_id = uuid.uuid4().hex[:16]
    key = f"uploads/{submission_id}/{data['safeFileName']}"
    now = common.utc_now()

    common.table().put_item(
        Item={
            "PK": f"SUB#{submission_id}",
            "SK": "META",
            "gsi1pk": common.SUBMISSION_PARTITION,
            "gsi1sk": now,
            "submissionId": submission_id,
            "teamName": data["teamName"],
            "filmTitle": data["filmTitle"],
            "email": data["email"],
            "category": data["category"],
            "teamSize": data["teamSize"],
            "s3Key": key,
            "status": common.STATUS_PENDING,
            "createdAt": now,
        },
        ConditionExpression="attribute_not_exists(PK)",
    )

    upload = common.s3().generate_presigned_post(
        Bucket=os.environ["UPLOAD_BUCKET"],
        Key=key,
        Conditions=[["content-length-range", 1, data["maxBytes"]]],
        ExpiresIn=900,
    )

    # Log identifiers only; never log the applicant's email address.
    common.logger.info("submission created id=%s category=%s", submission_id, data["category"])
    return common.response(201, {"submissionId": submission_id, "upload": upload})
