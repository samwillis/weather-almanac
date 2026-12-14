import os
from functools import lru_cache

import boto3
from botocore.config import Config

BUCKET = "weather-reports"
FILES = {
    "temperature.png": "image/png", "rainfall.png": "image/png", "history.png": "image/png",
    "sources.json": "application/json", "analysis.json": "application/json", "daily.csv": "text/csv",
}


@lru_cache(maxsize=1)
def client():
    return boto3.client(
        "s3", endpoint_url=os.environ["AWS_ENDPOINT_URL_S3"],
        region_name=os.environ["AWS_REGION"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"},
                      connect_timeout=10, read_timeout=30, retries={"max_attempts": 2}),
    )


def put(prefix, name, content):
    client().put_object(Bucket=BUCKET, Key=f"{prefix}/{name}", Body=content, ContentType=FILES[name])


def get(prefix, name):
    return client().get_object(Bucket=BUCKET, Key=f"{prefix}/{name}")["Body"].read()
