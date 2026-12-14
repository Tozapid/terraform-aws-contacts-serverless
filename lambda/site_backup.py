"""Backups of the whole site to its own S3 bucket (site-backup.tf).

The same file is in every *-serverless module; what it backs up comes from
the environment, so that the file itself does not change from one to the
next:

  BACKUP_BUCKET   the bucket of the backups, made by the module.
  TABLE_NAME      the DynamoDB table, every item as DynamoDB JSON.
  USER_POOL_ID    the Cognito users: attributes, groups, two-factor state.
                  Cognito gives no passwords: a restored user sets a new one.
  FILE_BUCKETS    JSON {"name": "bucket"}: the buckets of the users' files.
  SSM_PATH        the SSM parameters under this path, such as /<name>/,
                  those of the module and those put by hand; SecureString
                  values decrypted (the bucket encrypts everything with
                  SSE-KMS).
  ADMIN_GROUP     the Cognito group that may see and change the backups;
  ADMIN_EMAIL     or, on a site of one user without groups, that user.
  APP_VERSION     the version of the module, kept in each backup: a backup
                  is put back into the version it came from, or a newer one.
  SCHEDULE_NAME, SCHEDULE_GROUP
                  the EventBridge Scheduler schedule that starts the backup;
                  the settings rewrite its time.

In the bucket:

  settings.json                       how often, when, how long to keep.
  lock.json                           the backup under way, if any.
  backups/<id>/manifest.json          what the backup holds, its state.
  backups/<id>/table.jsonl.gz         the items, one per line.
  backups/<id>/users.json.gz          the users and the groups.
  backups/<id>/ssm.json.gz            the parameters.
  backups/<id>/files-<n>.jsonl.gz     the files: {"b", "k", "e", "s"}.
  blobs/<name>/<etag>/<key>           the content of each file, kept once
                                      for every backup that lists it.

A file is copied only when no earlier backup has the same content under the
same key; deleting a backup deletes the blobs no other backup lists. The
<id> is the UTC time the backup started, 20261214T030000Z, so that the
names sort by age. A long backup goes on in a new invocation of the
function before the old one runs out of time.

scripts/restore_backup.py puts a backup back (see README, Backups).
"""

import gzip
import json
import os
import re
import tempfile
import time
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError

FREQUENCIES = ("hourly", "daily", "weekly", "monthly")
WEEKDAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
HOURS = (1, 2, 3, 4, 6, 8, 12)
DEFAULTS = {
    "enabled": True,
    "frequency": "daily",
    "hours": 6,
    "time": "03:00",
    "weekday": "SUN",
    "day": 1,
    "timezone": "UTC",
    "retention_days": 30,
    "keep_min": 3,
}
# A backup takes over the lock of another whose heartbeat is older.
STALE_SECONDS = 20 * 60
# A new invocation goes on when less than this is left.
RESERVE_MS = 120_000
# Files listed per part.
PART_FILES = 5000

_clients = {}


def client(name):
    if name not in _clients:
        _clients[name] = boto3.client(name)
    return _clients[name]


def env(name, default=""):
    return os.environ.get(name, default)


def bucket():
    return env("BACKUP_BUCKET")


def now():
    return datetime.now(timezone.utc)


def stamp(moment):
    return moment.strftime("%Y%m%dT%H%M%SZ")


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_id(backup_id):
    return datetime.strptime(backup_id, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


# S3 ------------------------------------------------------------------------


def get_json(key, default=None):
    try:
        body = client("s3").get_object(Bucket=bucket(), Key=key)["Body"].read()
    except ClientError as error:
        if error.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return default
        raise
    if key.endswith(".gz"):
        body = gzip.decompress(body)
    return json.loads(body)


def put_json(key, value, **extra):
    body = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str).encode()
    if key.endswith(".gz"):
        body = gzip.compress(body)
    client("s3").put_object(Bucket=bucket(), Key=key, Body=body, ContentType="application/json", **extra)
    return len(body)


def keys(prefix, bucket_name=None):
    """Every object under prefix: (key, etag, size)."""
    paginator = client("s3").get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket_name or bucket(), Prefix=prefix):
        for item in page.get("Contents", []):
            yield item["Key"], item["ETag"].strip('"'), item["Size"]


def delete_keys(names):
    names = list(names)
    for start in range(0, len(names), 1000):
        chunk = names[start:start + 1000]
        client("s3").delete_objects(Bucket=bucket(), Delete={"Objects": [{"Key": name} for name in chunk], "Quiet": True})


# Settings and schedule -----------------------------------------------------


def settings():
    stored = get_json("settings.json", {}) or {}
    return {**DEFAULTS, **{key: value for key, value in stored.items() if key in DEFAULTS}}


class Invalid(Exception):
    def __init__(self, field):
        super().__init__(field)
        self.field = field


def validate(body):
    """The settings of a PUT, merged into the stored ones, or Invalid."""
    current = settings()
    result = dict(current)
    for key in DEFAULTS:
        if key in body:
            result[key] = body[key]
    if not isinstance(result["enabled"], bool):
        raise Invalid("enabled")
    if result["frequency"] not in FREQUENCIES:
        raise Invalid("frequency")
    if not isinstance(result["hours"], int) or result["hours"] not in HOURS:
        raise Invalid("hours")
    if not isinstance(result["time"], str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", result["time"]):
        raise Invalid("time")
    if result["weekday"] not in WEEKDAYS:
        raise Invalid("weekday")
    if not isinstance(result["day"], int) or not 1 <= result["day"] <= 28:
        raise Invalid("day")
    if not isinstance(result["timezone"], str) or not re.fullmatch(r"[A-Za-z0-9_+\-/]{1,64}", result["timezone"]):
        raise Invalid("timezone")
    if not isinstance(result["retention_days"], int) or not 1 <= result["retention_days"] <= 3650:
        raise Invalid("retention_days")
    if not isinstance(result["keep_min"], int) or not 0 <= result["keep_min"] <= 100:
        raise Invalid("keep_min")
    return result


def expression(conf):
    """The schedule expression of EventBridge Scheduler for the settings."""
    hour, minute = (int(part) for part in conf["time"].split(":"))
    if conf["frequency"] == "hourly":
        return "cron(%d %d/%d * * ? *)" % (minute, hour % conf["hours"], conf["hours"])
    if conf["frequency"] == "weekly":
        return "cron(%d %d ? * %s *)" % (minute, hour, conf["weekday"])
    if conf["frequency"] == "monthly":
        return "cron(%d %d %d * ? *)" % (minute, hour, conf["day"])
    return "cron(%d %d * * ? *)" % (minute, hour)


def apply_schedule(conf):
    """Rewrites the schedule: its expression, time zone and state."""
    scheduler = client("scheduler")
    name, group = env("SCHEDULE_NAME"), env("SCHEDULE_GROUP", "default")
    current = scheduler.get_schedule(Name=name, GroupName=group)
    update = {
        "Name": name,
        "GroupName": group,
        "ScheduleExpression": expression(conf),
        "ScheduleExpressionTimezone": conf["timezone"],
        "State": "ENABLED" if conf["enabled"] else "DISABLED",
        "FlexibleTimeWindow": current["FlexibleTimeWindow"],
        "Target": current["Target"],
    }
    for key in ("Description", "ActionAfterCompletion", "KmsKeyArn", "StartDate", "EndDate"):
        if current.get(key):
            update[key] = current[key]
    try:
        scheduler.update_schedule(**update)
    except ClientError as error:
        if error.response["Error"]["Code"] == "ValidationException":
            raise Invalid("timezone") from error
        raise


# The backup ----------------------------------------------------------------


def take_lock(backup_id):
    """Takes lock.json for backup_id; False when another backup holds it."""
    record = {"id": backup_id, "heartbeat": time.time()}
    try:
        put_json("lock.json", record, IfNoneMatch="*")
        return True
    except ClientError as error:
        if error.response["Error"]["Code"] not in ("PreconditionFailed", "ConditionalRequestConflict"):
            raise
    held = get_json("lock.json", {}) or {}
    if held.get("id") == backup_id or time.time() - held.get("heartbeat", 0) > STALE_SECONDS:
        if held.get("id") and held.get("id") != backup_id:
            fail(held["id"], "lost")
        put_json("lock.json", record)
        return True
    return False


def beat(backup_id):
    put_json("lock.json", {"id": backup_id, "heartbeat": time.time()})


def release(backup_id):
    held = get_json("lock.json", {}) or {}
    if held.get("id") == backup_id:
        client("s3").delete_object(Bucket=bucket(), Key="lock.json")


def manifest_key(backup_id):
    return "backups/%s/manifest.json" % backup_id


def fail(backup_id, reason):
    manifest = get_json(manifest_key(backup_id))
    if manifest and manifest.get("status") == "running":
        manifest.update(status="failed", error=reason, finished=iso(now()))
        put_json(manifest_key(backup_id), manifest)


def start(trigger):
    """Starts a backup; its id, or None while another one runs."""
    backup_id = stamp(now())
    if not take_lock(backup_id):
        return None
    put_json(manifest_key(backup_id), {
        "id": backup_id,
        "status": "running",
        "trigger": trigger,
        "version": env("APP_VERSION"),
        "started": iso(now()),
        "parts": {},
        "counts": {},
        "bytes": 0,
        "files_parts": 0,
    })
    return backup_id


def dump_table(backup_id):
    """Every item of the table, one DynamoDB JSON object per line."""
    name = env("TABLE_NAME")
    count = 0
    with tempfile.TemporaryFile() as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb") as out:
            for page in client("dynamodb").get_paginator("scan").paginate(TableName=name, ConsistentRead=True):
                for item in page.get("Items", []):
                    out.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
                    count += 1
        size = raw.tell()
        raw.seek(0)
        client("s3").upload_fileobj(raw, bucket(), "backups/%s/table.jsonl.gz" % backup_id,
                                    ExtraArgs={"ContentType": "application/gzip"})
    return count, size


def dump_users(backup_id):
    """The users with their attributes, groups and two-factor state."""
    cognito = client("cognito-idp")
    pool = env("USER_POOL_ID")
    groups = []
    for page in cognito.get_paginator("list_groups").paginate(UserPoolId=pool):
        for group in page.get("Groups", []):
            groups.append({key: group.get(key) for key in ("GroupName", "Description", "Precedence") if group.get(key) is not None})
    users = []
    for page in cognito.get_paginator("list_users").paginate(UserPoolId=pool):
        for user in page.get("Users", []):
            name = user["Username"]
            detail = cognito.admin_get_user(UserPoolId=pool, Username=name)
            member = []
            for group_page in cognito.get_paginator("admin_list_groups_for_user").paginate(UserPoolId=pool, Username=name):
                member += [group["GroupName"] for group in group_page.get("Groups", [])]
            users.append({
                "Username": name,
                "Attributes": {item["Name"]: item["Value"] for item in user.get("Attributes", [])},
                "Enabled": user.get("Enabled", True),
                "UserStatus": user.get("UserStatus"),
                "Created": user.get("UserCreateDate"),
                "MFA": detail.get("UserMFASettingList", []),
                "PreferredMFA": detail.get("PreferredMfaSetting"),
                "Groups": member,
            })
    size = put_json("backups/%s/users.json.gz" % backup_id, {"pool": pool, "groups": groups, "users": users})
    return len(users), size


def dump_parameters(backup_id):
    found = []
    pages = client("ssm").get_paginator("get_parameters_by_path").paginate(Path=env("SSM_PATH"), Recursive=True, WithDecryption=True)
    for page in pages:
        found += [{"Name": item["Name"], "Type": item["Type"], "Value": item["Value"]} for item in page.get("Parameters", [])]
    size = put_json("backups/%s/ssm.json.gz" % backup_id, {"path": env("SSM_PATH"), "parameters": found})
    return len(found), size


def blob_key(name, etag, key):
    return "blobs/%s/%s/%s" % (name, etag, key)


def copy_files(backup_id, context, cursor):
    """Lists the file buckets from cursor on and copies new content.

    Returns the cursor to go on from in a new invocation, or None when every
    bucket is done.
    """
    sources = sorted(json.loads(env("FILE_BUCKETS", "{}") or "{}").items())
    manifest = get_json(manifest_key(backup_id))
    s3 = client("s3")
    index = cursor.get("bucket", 0)
    token = cursor.get("token")
    while index < len(sources):
        name, source = sources[index]
        have = {key[len("blobs/%s/" % name):] for key, _, _ in keys("blobs/%s/" % name)}
        while True:
            args = {"Bucket": source, "MaxKeys": min(1000, PART_FILES)}
            if token:
                args["ContinuationToken"] = token
            listed = []
            files = 0
            while files < PART_FILES:
                page = s3.list_objects_v2(**args)
                for item in page.get("Contents", []):
                    etag = item["ETag"].strip('"')
                    if "%s/%s" % (etag, item["Key"]) not in have:
                        copy_source = {"Bucket": source, "Key": item["Key"]}
                        s3.copy(copy_source, bucket(), blob_key(name, etag, item["Key"]))
                        manifest["bytes"] += item["Size"]
                    listed.append({"b": name, "k": item["Key"], "e": etag, "s": item["Size"]})
                    files += 1
                token = page.get("NextContinuationToken")
                if not token:
                    break
                args["ContinuationToken"] = token
                if context and context.get_remaining_time_in_millis() < RESERVE_MS:
                    break
            if listed:
                part = manifest["files_parts"]
                manifest["files_parts"] = part + 1
                put_json("backups/%s/files-%d.jsonl.gz" % (backup_id, part), listed)
                manifest["counts"]["files"] = manifest["counts"].get("files", 0) + len(listed)
                manifest["counts"]["files_bytes"] = manifest["counts"].get("files_bytes", 0) + sum(item["s"] for item in listed)
            put_json(manifest_key(backup_id), manifest)
            if not token:
                break
            if context and context.get_remaining_time_in_millis() < RESERVE_MS:
                return {"bucket": index, "token": token}
        index += 1
        token = None
        if context and context.get_remaining_time_in_millis() < RESERVE_MS and index < len(sources):
            return {"bucket": index}
    return None


def go_on(backup_id, cursor):
    client("lambda").invoke(
        FunctionName=env("AWS_LAMBDA_FUNCTION_NAME"),
        InvocationType="Event",
        Payload=json.dumps({"action": "continue", "id": backup_id, "cursor": cursor}).encode(),
    )


def run(backup_id, context, cursor=None):
    """Takes the backup, or goes on with it from cursor."""
    beat(backup_id)
    try:
        if cursor is None:
            manifest = get_json(manifest_key(backup_id))
            for part, dump in (("table", dump_table), ("users", dump_users), ("ssm", dump_parameters)):
                enabled = {"table": env("TABLE_NAME"), "users": env("USER_POOL_ID"), "ssm": env("SSM_PATH")}[part]
                if not enabled:
                    continue
                count, size = dump(backup_id)
                manifest["parts"][part] = True
                manifest["counts"][part] = count
                manifest["bytes"] += size
            put_json(manifest_key(backup_id), manifest)
            cursor = {}
        rest = copy_files(backup_id, context, cursor)
        if rest is not None:
            beat(backup_id)
            go_on(backup_id, rest)
            return
        manifest = get_json(manifest_key(backup_id))
        manifest["parts"]["files"] = bool(json.loads(env("FILE_BUCKETS", "{}") or "{}"))
        manifest.update(status="done", finished=iso(now()))
        put_json(manifest_key(backup_id), manifest)
    except Exception as error:
        fail(backup_id, "%s: %s" % (type(error).__name__, error))
        release(backup_id)
        raise
    release(backup_id)
    prune()


# Retention -----------------------------------------------------------------


def manifests():
    """Every backup's manifest, newest first."""
    ids = set()
    for key, _, _ in keys("backups/"):
        parts = key.split("/")
        if len(parts) >= 3:
            ids.add(parts[1])
    result = []
    for backup_id in sorted(ids, reverse=True):
        manifest = get_json(manifest_key(backup_id))
        result.append(manifest or {"id": backup_id, "status": "broken"})
    return result


def remove(backup_id):
    delete_keys(key for key, _, _ in keys("backups/%s/" % backup_id))


def collect_blobs():
    """Deletes the blobs that no backup lists."""
    used = set()
    for key, _, _ in keys("backups/"):
        if re.search(r"/files-\d+\.jsonl\.gz$", key):
            for item in get_json(key, []):
                used.add(blob_key(item["b"], item["e"], item["k"]))
    delete_keys(key for key, _, _ in keys("blobs/") if key not in used)


def prune():
    """Deletes what is older than retention_days, keeping keep_min."""
    conf = settings()
    held = (get_json("lock.json", {}) or {}).get("id")
    cutoff = now() - timedelta(days=conf["retention_days"])
    kept = 0
    removed = False
    for manifest in manifests():
        if manifest["id"] == held:
            continue
        if manifest.get("status") == "done" and kept < conf["keep_min"]:
            kept += 1
            continue
        try:
            old = parse_id(manifest["id"]) < cutoff
        except ValueError:
            old = True
        if old:
            remove(manifest["id"])
            removed = True
    if removed:
        collect_blobs()


# API -----------------------------------------------------------------------


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body, ensure_ascii=False, default=str),
    }


def is_admin(event):
    claims = (((event.get("requestContext") or {}).get("authorizer") or {}).get("jwt") or {}).get("claims") or {}
    groups = claims.get("cognito:groups") or []
    if isinstance(groups, str):
        # API Gateway passes a list claim as a string such as "[admins other]".
        groups = groups.strip("[]").replace(",", " ").split()
    if env("ADMIN_GROUP") and env("ADMIN_GROUP") in groups:
        return True
    email = str(claims.get("email") or "").lower()
    return bool(env("ADMIN_EMAIL")) and email == env("ADMIN_EMAIL").lower()


def summary(manifest):
    return {key: manifest.get(key) for key in ("id", "status", "trigger", "version", "started", "finished", "bytes", "counts", "error")}


def api(event):
    if not is_admin(event):
        return respond(403, {"error": "forbidden"})
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath", "").rstrip("/")
    tail = path.split("/api/backups", 1)[-1].strip("/")
    if method == "GET" and not tail:
        held = get_json("lock.json", {}) or {}
        return respond(200, {
            "settings": settings(),
            "expression": expression(settings()),
            "running": held.get("id"),
            "backups": [summary(item) for item in manifests()],
            "bucket": bucket(),
            "version": env("APP_VERSION"),
            "contents": {
                "table": bool(env("TABLE_NAME")),
                "users": bool(env("USER_POOL_ID")),
                "files": sorted(json.loads(env("FILE_BUCKETS", "{}") or "{}")),
                "ssm": env("SSM_PATH"),
            },
        })
    if method == "PUT" and tail == "settings":
        try:
            body = json.loads(event.get("body") or "{}")
        except ValueError:
            return respond(400, {"error": "invalid", "field": "body"})
        if not isinstance(body, dict):
            return respond(400, {"error": "invalid", "field": "body"})
        try:
            conf = validate(body)
            apply_schedule(conf)
        except Invalid as invalid:
            return respond(400, {"error": "invalid", "field": invalid.field})
        put_json("settings.json", conf)
        return respond(200, {"settings": conf, "expression": expression(conf)})
    if method == "POST" and not tail:
        backup_id = start("manual")
        if not backup_id:
            return respond(409, {"error": "running"})
        client("lambda").invoke(
            FunctionName=env("AWS_LAMBDA_FUNCTION_NAME"),
            InvocationType="Event",
            Payload=json.dumps({"action": "run", "id": backup_id}).encode(),
        )
        return respond(202, {"id": backup_id})
    if method == "DELETE" and re.fullmatch(r"\d{8}T\d{6}Z", tail or ""):
        if (get_json("lock.json", {}) or {}).get("id") == tail:
            return respond(409, {"error": "running"})
        remove(tail)
        collect_blobs()
        return respond(200, {"deleted": tail})
    return respond(404, {"error": "not_found"})


def handler(event, context):
    if "requestContext" in event:
        return api(event)
    action = event.get("action")
    if action == "scheduled":
        backup_id = start("scheduled")
        if backup_id:
            run(backup_id, context)
        return {"id": backup_id}
    if action == "run":
        run(event["id"], context)
        return {"id": event["id"]}
    if action == "continue":
        run(event["id"], context, event.get("cursor") or {})
        return {"id": event["id"]}
    raise ValueError("unknown action %r" % action)
