"""Backups of the whole site to its own S3 bucket (site-backup.tf).

The same file is in every *-serverless module; what it backs up comes from
the environment, so that the file itself does not change from one to the
next:

  BACKUP_BUCKET   the bucket of the backups, made by the module.
  SITE_NAME       the name of the site, the start of each archive's name.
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

Every backup is full: one archive that holds the whole site, whatever the
backups before it hold, so that any backup can be deleted or put back alone.

In the bucket:

  settings.json                       how often, when, how long to keep.
  lock.json                           the backup under way, if any.
  backups/<name>-<version>-<id>.tar.gz
                                      the backup.
  state/<id>.json                     its state, what it holds, its size.
  state/<id>.pending                  the end of the archive not yet
                                      uploaded, between two invocations.

In the archive:

  table.jsonl                         the items, one per line.
  users.json                          the users and the groups.
  ssm.json                            the parameters.
  files/<name>/<key>                  the files, with their content type
                                      and metadata in the PAX headers
                                      SITEBACKUP.*.
  manifest.json                       what the backup holds, last.

The <id> is the UTC time the backup started, 20261214T030000Z, so that the
names sort by age. The archive goes up as an S3 multipart upload; a long
backup goes on in a new invocation of the function before the old one runs
out of time, each invocation adding a gzip member of its own (gzip and tar
read them as one stream).

scripts/restore_backup.py puts a backup back (see README, Backups).
"""

import gzip
import io
import json
import os
import re
import tarfile
import tempfile
import time
import zlib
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
    # How many backups to keep, the newest of each hour, day, week and month
    # (see keep()); 3 of each by default, so a backup lives about 3 months.
    "keep_hourly": 3,
    "keep_daily": 3,
    "keep_weekly": 3,
    "keep_monthly": 3,
}
KEEP = (
    ("keep_hourly", "hourly"),
    ("keep_daily", "daily"),
    ("keep_weekly", "weekly"),
    ("keep_monthly", "monthly"),
)


def applies(kind, frequency):
    """Whether a rule of KEEP counts for backups of this frequency: those no
    finer than it (every month keeps months only, every week weeks and
    months, and so on)."""
    order = [name for _, name in KEEP]
    return order.index(kind) >= order.index(frequency)


# A failed backup is kept this long, for its error, unless a newer one is done.
FAILED_DAYS = 7
# A backup takes over the lock of another whose heartbeat is older.
STALE_SECONDS = 20 * 60
# A new invocation goes on when less than this is left.
RESERVE_MS = 120_000
# The parts of the upload: S3 wants at least 5 MiB in all but the last.
PART_BYTES = 64 * 1024 * 1024
MIN_PART_BYTES = 5 * 1024 * 1024
# Read from S3 in pieces of this size.
CHUNK_BYTES = 8 * 1024 * 1024
# Photos and attachments are mostly compressed already.
GZIP_LEVEL = 3
# The PAX headers of a file in the archive.
PAX = "SITEBACKUP."
KEPT_HEADERS = ("ContentType", "CacheControl", "ContentDisposition", "ContentEncoding", "ContentLanguage")
ID_PATTERN = r"\d{8}T\d{6}Z"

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


def file_buckets():
    return sorted(json.loads(env("FILE_BUCKETS", "{}") or "{}").items())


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
    for key, _ in KEEP:
        if not isinstance(result[key], int) or isinstance(result[key], bool) or not 0 <= result[key] <= 100:
            raise Invalid(key)
    if not any(result[key] for key, kind in KEEP if applies(kind, result["frequency"])):
        raise Invalid("keep_" + result["frequency"])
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


# The archive ---------------------------------------------------------------


def clean(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-")


def archive_name(backup_id):
    """<name>-<version>-<id>.tar.gz, such as wiki-v1.10.0-20261214T030000Z.tar.gz."""
    name = env("SITE_NAME") or re.sub(r"-backups-\d+$", "", bucket()) or "site"
    version = env("APP_VERSION") or "unknown"
    return "%s-%s-%s.tar.gz" % (clean(name), clean(version), backup_id)


class Archive:
    """The tar.gz of one backup, uploaded in parts as it grows.

    Each invocation writes one gzip member; what it leaves under 5 MiB at the
    end waits in state/<id>.pending for the next one.
    """

    def __init__(self, manifest):
        self.manifest = manifest
        self.upload = manifest["upload"]
        self.buffer = tempfile.TemporaryFile()
        self.zip = zlib.compressobj(GZIP_LEVEL, zlib.DEFLATED, 31)
        pending = "state/%s.pending" % manifest["id"]
        if self.upload.get("pending"):
            body = client("s3").get_object(Bucket=bucket(), Key=pending)["Body"]
            while True:
                chunk = body.read(CHUNK_BYTES)
                if not chunk:
                    break
                self.buffer.write(chunk)

    def raw(self, data):
        self.buffer.write(self.zip.compress(data))
        if self.buffer.tell() >= PART_BYTES:
            self.send()

    def add(self, name, size, chunks, pax=None):
        """One member of the tar: its header, its content, the padding."""
        info = tarfile.TarInfo(name)
        info.size = size
        info.mtime = int(time.time())
        info.mode = 0o600
        if pax:
            info.pax_headers = pax
        self.raw(info.tobuf(format=tarfile.PAX_FORMAT, encoding="utf-8", errors="surrogateescape"))
        written = 0
        for chunk in chunks:
            chunk = chunk[:size - written]
            written += len(chunk)
            self.raw(chunk)
            if written >= size:
                break
        if written < size:
            raise IOError("%s: %d bytes of %d" % (name, written, size))
        if size % tarfile.BLOCKSIZE:
            self.raw(b"\0" * (tarfile.BLOCKSIZE - size % tarfile.BLOCKSIZE))

    def add_bytes(self, name, data):
        self.add(name, len(data), [data])

    def add_file(self, name, handle, size):
        handle.seek(0)
        self.add(name, size, iter(lambda: handle.read(CHUNK_BYTES), b""))

    def send(self):
        """Uploads the buffer as the next part."""
        number = len(self.upload["parts"]) + 1
        size = self.buffer.seek(0, io.SEEK_END)
        self.buffer.seek(0)
        answer = client("s3").upload_part(Bucket=bucket(), Key=self.manifest["archive"], UploadId=self.upload["id"],
                                          PartNumber=number, Body=self.buffer)
        self.upload["parts"].append({"PartNumber": number, "ETag": answer["ETag"]})
        self.manifest["bytes"] += size
        self.buffer.close()
        self.buffer = tempfile.TemporaryFile()

    def pause(self):
        """Ends this invocation's member; keeps what is too small for a part."""
        self.buffer.write(self.zip.flush())
        key = "state/%s.pending" % self.manifest["id"]
        if self.buffer.tell() >= MIN_PART_BYTES:
            self.send()
            if self.upload.get("pending"):
                client("s3").delete_object(Bucket=bucket(), Key=key)
            self.upload["pending"] = False
        else:
            self.buffer.seek(0)
            client("s3").upload_fileobj(self.buffer, bucket(), key)
            self.upload["pending"] = True
        self.buffer.close()

    def finish(self):
        """The end of the tar, the last part, and the archive is whole."""
        self.raw(b"\0" * (tarfile.BLOCKSIZE * 2))
        self.buffer.write(self.zip.flush())
        self.send()
        self.buffer.close()
        client("s3").complete_multipart_upload(Bucket=bucket(), Key=self.manifest["archive"], UploadId=self.upload["id"],
                                               MultipartUpload={"Parts": self.upload["parts"]})
        if self.upload.get("pending"):
            client("s3").delete_object(Bucket=bucket(), Key="state/%s.pending" % self.manifest["id"])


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
    return "state/%s.json" % backup_id


def abort(manifest):
    """Drops the unfinished upload of a backup and what waits for it."""
    upload = manifest.get("upload") or {}
    if upload.get("id"):
        try:
            client("s3").abort_multipart_upload(Bucket=bucket(), Key=manifest["archive"], UploadId=upload["id"])
        except ClientError:
            pass
    client("s3").delete_object(Bucket=bucket(), Key="state/%s.pending" % manifest["id"])


def fail(backup_id, reason):
    manifest = get_json(manifest_key(backup_id))
    if manifest and manifest.get("status") == "running":
        abort(manifest)
        manifest.update(status="failed", error=reason, finished=iso(now()))
        manifest.pop("upload", None)
        put_json(manifest_key(backup_id), manifest)


def start(trigger):
    """Starts a backup; its id, or None while another one runs."""
    backup_id = stamp(now())
    if not take_lock(backup_id):
        return None
    archive = "backups/" + archive_name(backup_id)
    upload = client("s3").create_multipart_upload(Bucket=bucket(), Key=archive, ContentType="application/gzip")
    put_json(manifest_key(backup_id), {
        "id": backup_id,
        "status": "running",
        "trigger": trigger,
        "version": env("APP_VERSION"),
        "started": iso(now()),
        "archive": archive,
        "parts": {},
        "counts": {},
        "bytes": 0,
        "upload": {"id": upload["UploadId"], "parts": [], "pending": False},
    })
    return backup_id


def dump_table(archive):
    """Every item of the table, one DynamoDB JSON object per line."""
    name = env("TABLE_NAME")
    count = 0
    with tempfile.TemporaryFile() as out:
        for page in client("dynamodb").get_paginator("scan").paginate(TableName=name, ConsistentRead=True):
            for item in page.get("Items", []):
                out.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
                count += 1
        archive.add_file("table.jsonl", out, out.tell())
    return count


def dump_users(archive):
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
    archive.add_bytes("users.json", dumps({"pool": pool, "groups": groups, "users": users}))
    return len(users)


def dump_parameters(archive):
    found = []
    pages = client("ssm").get_paginator("get_parameters_by_path").paginate(Path=env("SSM_PATH"), Recursive=True, WithDecryption=True)
    for page in pages:
        found += [{"Name": item["Name"], "Type": item["Type"], "Value": item["Value"]} for item in page.get("Parameters", [])]
    archive.add_bytes("ssm.json", dumps({"path": env("SSM_PATH"), "parameters": found}))
    return len(found)


def dumps(value):
    return json.dumps(value, ensure_ascii=False, indent=1, default=str).encode()


def add_object(archive, name, source, key):
    """One file of a file bucket, with what it is served as."""
    got = client("s3").get_object(Bucket=source, Key=key)
    pax = {PAX + "bucket": name, PAX + "key": key, PAX + "etag": got.get("ETag", "").strip('"')}
    for header in KEPT_HEADERS:
        if got.get(header):
            pax[PAX + header] = got[header]
    if got.get("Metadata"):
        pax[PAX + "Metadata"] = json.dumps(got["Metadata"], ensure_ascii=False)
    size = got["ContentLength"]
    body = got["Body"]
    archive.add("files/%s/%s" % (name, key), size, iter(lambda: body.read(CHUNK_BYTES), b""), pax)
    return size


def copy_files(backup_id, archive, context, cursor):
    """Adds the files of the buckets from cursor on.

    Returns the cursor to go on from in a new invocation, or None when every
    bucket is done.
    """
    sources = file_buckets()
    counts = archive.manifest["counts"]
    s3 = client("s3")
    index = cursor.get("bucket", 0)
    after = cursor.get("after")
    while index < len(sources):
        name, source = sources[index]
        args = {"Bucket": source}
        while True:
            if after:
                args["StartAfter"] = after
            page = s3.list_objects_v2(**args)
            for item in page.get("Contents", []):
                if context and context.get_remaining_time_in_millis() < RESERVE_MS:
                    return {"bucket": index, "after": after}
                try:
                    size = add_object(archive, name, source, item["Key"])
                except ClientError as error:
                    # Deleted since it was listed.
                    if error.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                        raise
                    size = None
                if size is not None:
                    counts["files"] = counts.get("files", 0) + 1
                    counts["files_bytes"] = counts.get("files_bytes", 0) + size
                after = item["Key"]
            if not page.get("IsTruncated"):
                break
            beat(backup_id)
        index += 1
        after = None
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
        manifest = get_json(manifest_key(backup_id))
        archive = Archive(manifest)
        if cursor is None:
            for part, dump in (("table", dump_table), ("users", dump_users), ("ssm", dump_parameters)):
                enabled = {"table": env("TABLE_NAME"), "users": env("USER_POOL_ID"), "ssm": env("SSM_PATH")}[part]
                if not enabled:
                    continue
                manifest["counts"][part] = dump(archive)
                manifest["parts"][part] = True
            cursor = {}
        rest = copy_files(backup_id, archive, context, cursor)
        if rest is not None:
            archive.pause()
            put_json(manifest_key(backup_id), manifest)
            beat(backup_id)
            go_on(backup_id, rest)
            return
        manifest["parts"]["files"] = [name for name, _ in file_buckets()]
        manifest.update(status="done", finished=iso(now()))
        inside = {key: value for key, value in manifest.items() if key not in ("upload", "bytes")}
        inside["name"] = env("SITE_NAME")
        archive.add_bytes("manifest.json", dumps(inside))
        archive.finish()
        manifest.pop("upload")
        put_json(manifest_key(backup_id), manifest)
    except Exception as error:
        fail(backup_id, "%s: %s" % (type(error).__name__, error))
        release(backup_id)
        raise
    release(backup_id)
    drop_incremental()
    prune()


# Retention -----------------------------------------------------------------


def manifests():
    """Every backup's state, newest first."""
    result = []
    for key, _, _ in sorted(keys("state/"), reverse=True):
        found = re.fullmatch(r"state/(%s)\.json" % ID_PATTERN, key)
        if found:
            result.append(get_json(key) or {"id": found.group(1), "status": "broken"})
    return result


def remove(backup_id):
    manifest = get_json(manifest_key(backup_id)) or {}
    if manifest.get("upload"):
        abort(manifest)
    if manifest.get("archive"):
        client("s3").delete_object(Bucket=bucket(), Key=manifest["archive"])
    delete_keys(key for key, _, _ in keys("state/%s." % backup_id))


def drop_incremental():
    """Deletes the backups of the versions before full archives.

    They were backups/<id>/ with the files in blobs/, shared between them;
    a full backup now holds everything they held.
    """
    delete_keys(key for key, _, _ in keys("backups/") if "/" in key[len("backups/"):])
    delete_keys(key for key, _, _ in keys("blobs/"))


def zone(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        return timezone.utc


def period(moment, kind):
    """The hour, day, ISO week or month a moment falls in."""
    if kind == "hourly":
        return moment.strftime("%Y-%m-%d %H")
    if kind == "daily":
        return moment.strftime("%Y-%m-%d")
    if kind == "weekly":
        year, week, _ = moment.isocalendar()
        return "%d-W%02d" % (year, week)
    return moment.strftime("%Y-%m")


def keep(items, conf):
    """{id: [why]} of the finished backups to keep.

    Grandfather-father-son, as restic forget --keep-daily and the like: the
    newest backup of each of the last keep_daily days that have one, of the
    last keep_weekly weeks, keep_monthly months, keep_hourly hours, of the
    rules no finer than the frequency (applies()). One
    backup may count for several; periods without a backup do not count.
    Days start at midnight in the time zone of the settings.
    """
    tz = zone(conf["timezone"])
    done = []
    for item in items:
        if item.get("status") != "done":
            continue
        try:
            done.append((item["id"], parse_id(item["id"]).astimezone(tz)))
        except ValueError:
            continue
    done.sort(reverse=True)
    reasons = {}
    for key, kind in KEEP:
        # Only the rules no finer than the backups, as on the page.
        if not applies(kind, conf["frequency"]):
            continue
        seen = set()
        for backup_id, moment in done:
            if len(seen) >= conf[key]:
                break
            mark = period(moment, kind)
            if mark in seen:
                continue
            seen.add(mark)
            reasons.setdefault(backup_id, []).append(kind)
    return reasons


def prune():
    """Deletes the finished backups keep() does not keep, and failed ones
    once a newer backup is done or after FAILED_DAYS."""
    conf = settings()
    held = (get_json("lock.json", {}) or {}).get("id")
    items = manifests()
    kept = keep(items, conf)
    newest_done = max((item["id"] for item in items if item.get("status") == "done"), default="")
    cutoff = stamp(now() - timedelta(days=FAILED_DAYS))
    for manifest in items:
        backup_id = manifest["id"]
        if backup_id == held or backup_id in kept:
            continue
        if manifest.get("status") == "done" or backup_id < newest_done or backup_id < cutoff:
            remove(backup_id)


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
    result = {key: manifest.get(key) for key in ("id", "status", "trigger", "version", "started", "finished", "bytes", "counts", "error")}
    result["archive"] = (manifest.get("archive") or "").rsplit("/", 1)[-1] or None
    return result


def download(backup_id):
    """A link to the archive, good for an hour."""
    manifest = get_json(manifest_key(backup_id))
    if not manifest or manifest.get("status") != "done":
        return respond(404, {"error": "not_found"})
    name = manifest["archive"].rsplit("/", 1)[-1]
    url = client("s3").generate_presigned_url("get_object", ExpiresIn=3600, Params={
        "Bucket": bucket(),
        "Key": manifest["archive"],
        "ResponseContentDisposition": 'attachment; filename="%s"' % name,
    })
    return respond(200, {"url": url, "name": name})


def api(event):
    if not is_admin(event):
        return respond(403, {"error": "forbidden"})
    method = event["requestContext"]["http"]["method"]
    path = event.get("rawPath", "").rstrip("/")
    tail = path.split("/api/backups", 1)[-1].strip("/")
    if method == "GET" and not tail:
        held = get_json("lock.json", {}) or {}
        items = manifests()
        kept = keep(items, settings())
        return respond(200, {
            "settings": settings(),
            "expression": expression(settings()),
            "running": held.get("id"),
            "backups": [dict(summary(item), keep=kept.get(item["id"], [])) for item in items],
            "bucket": bucket(),
            "version": env("APP_VERSION"),
            "contents": {
                "table": bool(env("TABLE_NAME")),
                "users": bool(env("USER_POOL_ID")),
                "files": [name for name, _ in file_buckets()],
                "ssm": env("SSM_PATH"),
            },
        })
    if method == "GET" and re.fullmatch(ID_PATTERN + "/download", tail or ""):
        return download(tail.split("/")[0])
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
    if method == "DELETE" and re.fullmatch(ID_PATTERN, tail or ""):
        if (get_json("lock.json", {}) or {}).get("id") == tail:
            return respond(409, {"error": "running"})
        remove(tail)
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
