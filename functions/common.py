"""Shared helpers. One DynamoDB table holds everything (partition key "pk"):

  service                 status of the evening, window, ends_at, callback_id, novm
  table#<id>              name, seats, token_hash, microvm_id, endpoint, tab_total
  tok#<sha256(token)>     table_id (lookup from the QR token)
  order#<id>              one order: wish, code, proposal, total, status, timings
  count#<window>#<table>  orders per table per window (limit)
  active                  orders currently using the AI or a VM (cost guard)
  avail                   menu items the barista switched off
"""

import hashlib
import json
import os
import time
from decimal import Decimal
from pathlib import Path

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
CONFIG = Path(__file__).parent / "config"
DAY = 24 * 3600


def now_ms():
    return int(time.time() * 1000)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def load_json(name):
    return json.loads((CONFIG / name).read_text(encoding="utf-8"))


TABLES = {t["id"]: t for t in load_json("tables.json")["tables"]}


def plain(value):
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def dynamo(value):
    if isinstance(value, list):
        return [dynamo(v) for v in value]
    if isinstance(value, dict):
        return {k: dynamo(v) for k, v in value.items()}
    if isinstance(value, float):
        return Decimal(str(value))
    return value


def get_item(pk):
    return plain(TABLE.get_item(Key={"pk": pk}, ConsistentRead=True).get("Item"))


def put_item(item):
    TABLE.put_item(Item=dynamo(dict(item, expires_at=int(time.time()) + DAY)))


def update_item(pk, fields, condition=None, values=None):
    """SET several attributes. Optional condition expression (uses :c* values)."""
    fields = dict(fields, expires_at=int(time.time()) + DAY)
    names = {f"#k{i}": k for i, k in enumerate(fields)}
    vals = {f":v{i}": dynamo(v) for i, v in enumerate(fields.values())}
    vals.update(dynamo(values or {}))
    kwargs = dict(Key={"pk": pk}, ExpressionAttributeNames=names,
                  ExpressionAttributeValues=vals,
                  UpdateExpression="SET " + ", ".join(f"#k{i} = :v{i}" for i in range(len(fields))))
    if condition:
        kwargs["ConditionExpression"] = condition
    try:
        TABLE.update_item(**kwargs)
        return True
    except ClientError as e:
        if condition and e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def bump(pk, delta, limit=None):
    """Atomic counter on attribute n. With a limit, refuses to go past it."""
    vals = {":d": delta, ":exp": int(time.time()) + DAY}
    kwargs = {}
    if limit is not None and delta > 0:
        kwargs["ConditionExpression"] = "attribute_not_exists(n) OR n < :lim"
        vals[":lim"] = limit
    try:
        TABLE.update_item(Key={"pk": pk}, UpdateExpression="ADD n :d SET expires_at = :exp",
                          ExpressionAttributeValues=vals, **kwargs)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def scan_prefix(prefix):
    items, start = [], None
    while True:
        kwargs = {"FilterExpression": Attr("pk").begins_with(prefix)}
        if start:
            kwargs["ExclusiveStartKey"] = start
        page = TABLE.scan(**kwargs)
        items += page.get("Items", [])
        start = page.get("LastEvaluatedKey")
        if not start:
            return [plain(i) for i in items]


def delete_item(pk):
    TABLE.delete_item(Key={"pk": pk})
