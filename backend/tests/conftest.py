import os
import sys

import boto3
import pytest
from moto import mock_aws

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

TABLE = "test-table"
BUCKET = "test-uploads"


@pytest.fixture(autouse=True)
def aws_env(monkeypatch):
    values = {
        "AWS_ACCESS_KEY_ID": "testing",
        "AWS_SECRET_ACCESS_KEY": "testing",
        "AWS_DEFAULT_REGION": "ap-south-1",
        "AWS_REGION": "ap-south-1",
        "TABLE_NAME": TABLE,
        "UPLOAD_BUCKET": BUCKET,
        "CATEGORIES": "Short Film,Documentary",
        "MAX_UPLOAD_MB": "100",
        "ENABLE_EMAIL": "false",
        "SENDER_EMAIL": "noreply@example.com",
        "EVENT_NAME": "Test Fest",
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def aws(aws_env):
    with mock_aws():
        import common

        common.reset_clients()
        boto3.client("dynamodb").create_table(
            TableName=TABLE,
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
                {"AttributeName": "gsi1pk", "AttributeType": "S"},
                {"AttributeName": "gsi1sk", "AttributeType": "S"},
            ],
            GlobalSecondaryIndexes=[
                {
                    "IndexName": "gsi1",
                    "KeySchema": [
                        {"AttributeName": "gsi1pk", "KeyType": "HASH"},
                        {"AttributeName": "gsi1sk", "KeyType": "RANGE"},
                    ],
                    "Projection": {"ProjectionType": "ALL"},
                }
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        boto3.client("s3").create_bucket(
            Bucket=BUCKET,
            CreateBucketConfiguration={"LocationConstraint": "ap-south-1"},
        )
        yield
        common.reset_clients()


def api_event(route, body=None, groups=None, sub="user-1", email="user@example.com", path_params=None):
    """Build an API Gateway HTTP API (payload v2) event."""
    import json

    claims = {"sub": sub, "email": email}
    if groups is not None:
        claims["cognito:groups"] = "[" + " ".join(groups) + "]"
    return {
        "routeKey": route,
        "body": json.dumps(body) if body is not None else None,
        "pathParameters": path_params or {},
        "requestContext": {"authorizer": {"jwt": {"claims": claims}}},
    }


VALID_SUBMISSION = {
    "teamName": "Night Owls",
    "filmTitle": "Last Local",
    "email": "Team@Example.com",
    "category": "Short Film",
    "teamSize": 4,
    "fileName": "last local final.mp4",
}
