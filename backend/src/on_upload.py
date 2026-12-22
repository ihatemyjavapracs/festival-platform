"""S3 ObjectCreated trigger - marks a submission as RECEIVED once its video
has actually landed in the bucket, then sends a confirmation email."""

import os
from urllib.parse import unquote_plus

from botocore.exceptions import ClientError

import common


def send_confirmation(item):
    if os.environ.get("ENABLE_EMAIL", "false").lower() != "true":
        return
    event_name = os.environ.get("EVENT_NAME", "the festival")
    try:
        common.ses().send_email(
            FromEmailAddress=os.environ["SENDER_EMAIL"],
            Destination={"ToAddresses": [item["email"]]},
            Content={
                "Simple": {
                    "Subject": {"Data": f"We received {item['filmTitle']} - {event_name}"},
                    "Body": {
                        "Text": {
                            "Data": (
                                f"Hi {item['teamName']},\n\n"
                                f"Your film \"{item['filmTitle']}\" has been received for "
                                f"{event_name}. Submission ID: {item['submissionId']}.\n\n"
                                "Good luck!"
                            )
                        }
                    },
                }
            },
        )
    except Exception:  # an email problem must never undo a successful upload
        common.logger.exception("confirmation email failed id=%s", item["submissionId"])


def handler(event, context):
    for record in event.get("Records", []):
        key = unquote_plus(record["s3"]["object"]["key"])
        size = record["s3"]["object"].get("size", 0)
        parts = key.split("/")
        if len(parts) < 3 or parts[0] != "uploads":
            common.logger.warning("ignoring unexpected key %s", key)
            continue

        submission_id = parts[1]
        try:
            result = common.table().update_item(
                Key={"PK": f"SUB#{submission_id}", "SK": "META"},
                UpdateExpression="SET #s = :received, receivedAt = :now, sizeBytes = :size",
                ConditionExpression="attribute_exists(PK) AND #s = :pending AND s3Key = :key",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={
                    ":received": common.STATUS_RECEIVED,
                    ":pending": common.STATUS_PENDING,
                    ":key": key,
                    ":now": common.utc_now(),
                    ":size": size,
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                common.logger.warning("no pending submission for key=%s", key)
                continue
            raise

        common.logger.info("upload received id=%s bytes=%s", submission_id, size)
        send_confirmation(result["Attributes"])
