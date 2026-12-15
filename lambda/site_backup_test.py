"""Tests of site_backup.py with in-memory stand-ins for the AWS clients.

The same file is in every *-serverless module, like site_backup.py.
"""

import gzip
import hashlib
import io
import json
import os
import tarfile
import unittest
from unittest import mock

from botocore.exceptions import ClientError

import site_backup


def error(code):
    return ClientError({"Error": {"Code": code, "Message": code}}, "op")


class Paginator:
    def __init__(self, pages):
        self.pages = pages

    def paginate(self, **kwargs):
        return self.pages(**kwargs)


class S3:
    def __init__(self):
        self.buckets = {}
        self.meta = {}
        self.uploads = {}

    def bucket(self, name):
        return self.buckets.setdefault(name, {})

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, **_):
        if IfNoneMatch == "*" and Key in self.bucket(Bucket):
            raise error("PreconditionFailed")
        body = Body if isinstance(Body, bytes) else Body.encode()
        self.bucket(Bucket)[Key] = body

    def upload_fileobj(self, fileobj, Bucket, Key, ExtraArgs=None):
        self.bucket(Bucket)[Key] = fileobj.read()

    def get_object(self, Bucket, Key):
        if Key not in self.bucket(Bucket):
            raise error("NoSuchKey")
        body = self.bucket(Bucket)[Key]
        meta = self.meta.get((Bucket, Key), {})
        return {"Body": io.BytesIO(body), "ContentLength": len(body), "ETag": '"%s"' % hashlib.md5(body).hexdigest(), **meta}

    def delete_object(self, Bucket, Key):
        self.bucket(Bucket).pop(Key, None)

    def delete_objects(self, Bucket, Delete):
        for item in Delete["Objects"]:
            self.bucket(Bucket).pop(item["Key"], None)

    def create_multipart_upload(self, Bucket, Key, **_):
        upload_id = "upload-%d" % (len(self.uploads) + 1)
        self.uploads[upload_id] = {"Bucket": Bucket, "Key": Key, "parts": {}}
        return {"UploadId": upload_id}

    def upload_part(self, Bucket, Key, UploadId, PartNumber, Body):
        body = Body.read()
        self.uploads[UploadId]["parts"][PartNumber] = body
        return {"ETag": '"%s"' % hashlib.md5(body).hexdigest()}

    def complete_multipart_upload(self, Bucket, Key, UploadId, MultipartUpload):
        upload = self.uploads.pop(UploadId)
        numbers = [part["PartNumber"] for part in MultipartUpload["Parts"]]
        assert numbers == sorted(upload["parts"]), numbers
        for number in numbers[:-1]:
            assert len(upload["parts"][number]) >= site_backup.MIN_PART_BYTES, "part %d is too small" % number
        self.bucket(Bucket)[Key] = b"".join(upload["parts"][number] for number in numbers)

    def abort_multipart_upload(self, Bucket, Key, UploadId):
        self.uploads.pop(UploadId, None)

    def generate_presigned_url(self, method, Params, ExpiresIn):
        return "https://s3.example/%s/%s?signed" % (Params["Bucket"], Params["Key"])

    def listing(self, Bucket, Prefix=""):
        return [{"Key": key, "ETag": '"%s"' % hashlib.md5(body).hexdigest(), "Size": len(body)}
                for key, body in sorted(self.bucket(Bucket).items()) if key.startswith(Prefix)]

    def list_objects_v2(self, Bucket, MaxKeys=1000, StartAfter="", Prefix=""):
        items = [item for item in self.listing(Bucket, Prefix) if item["Key"] > StartAfter]
        return {"Contents": items[:MaxKeys], "IsTruncated": len(items) > MaxKeys}

    def get_paginator(self, name):
        def pages(Bucket, Prefix=""):
            yield {"Contents": self.listing(Bucket, Prefix)}
        return Paginator(pages)


class DynamoDB:
    items = [{"pk": {"S": "USER#a@example.com"}, "sk": {"S": "CAR#1"}, "n": {"N": "3"}}]

    def get_paginator(self, name):
        return Paginator(lambda **_: iter([{"Items": self.items}]))


class Cognito:
    def get_paginator(self, name):
        pages = {
            "list_groups": [{"Groups": [{"GroupName": "admins", "Precedence": 1}]}],
            "list_users": [{"Users": [{"Username": "u1", "Enabled": True, "UserStatus": "CONFIRMED",
                                       "Attributes": [{"Name": "email", "Value": "a@example.com"}]}]}],
            "admin_list_groups_for_user": [{"Groups": [{"GroupName": "admins"}]}],
        }[name]
        return Paginator(lambda **_: iter(pages))

    def admin_get_user(self, UserPoolId, Username):
        return {"UserMFASettingList": ["SOFTWARE_TOKEN_MFA"], "PreferredMfaSetting": "SOFTWARE_TOKEN_MFA"}


class SSM:
    def get_paginator(self, name):
        def pages(Path, Recursive, WithDecryption):
            known = {"/site/key": "secret", "/site/google/token": "token", "/other/key": "no"}
            yield {"Parameters": [{"Name": key, "Type": "SecureString", "Value": value}
                                  for key, value in known.items() if key.startswith(Path)]}
        return Paginator(pages)


class Scheduler:
    def __init__(self):
        self.updates = []

    def get_schedule(self, Name, GroupName):
        return {"Name": Name, "FlexibleTimeWindow": {"Mode": "OFF"}, "Target": {"Arn": "arn:fn", "RoleArn": "arn:role"}}

    def update_schedule(self, **kwargs):
        if kwargs["ScheduleExpressionTimezone"] == "Nowhere/Land":
            raise error("ValidationException")
        self.updates.append(kwargs)


class Lambda:
    def __init__(self):
        self.calls = []

    def invoke(self, **kwargs):
        self.calls.append(json.loads(kwargs["Payload"]))


class Context:
    def __init__(self, left=900_000):
        self.left = left

    def get_remaining_time_in_millis(self):
        return self.left


ENV = {
    "BACKUP_BUCKET": "backups",
    "TABLE_NAME": "table",
    "USER_POOL_ID": "pool",
    "FILE_BUCKETS": json.dumps({"files": "files-bucket"}),
    "SSM_PATH": "/site/",
    "ADMIN_GROUP": "admins",
    "SCHEDULE_NAME": "site-backup",
    "SCHEDULE_GROUP": "default",
    "AWS_LAMBDA_FUNCTION_NAME": "site-backup",
    "APP_VERSION": "v1.2.3",
    "SITE_NAME": "site",
}


def request(method, path, body=None, admin=True):
    claims = {"email": "a@example.com", **({"cognito:groups": "[admins]"} if admin else {})}
    return {
        "rawPath": path,
        "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": claims}}},
        "body": json.dumps(body) if body is not None else None,
    }


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, ENV)
        self.env.start()
        self.s3, self.scheduler, self.lam = S3(), Scheduler(), Lambda()
        self.s3.bucket("files-bucket").update({"photos/a.jpg": b"jpeg", "photos/b.pdf": b"pdf"})
        self.s3.meta[("files-bucket", "photos/a.jpg")] = {"ContentType": "image/jpeg", "Metadata": {"owner": "a"}}
        site_backup._clients.clear()
        site_backup._clients.update({
            "s3": self.s3, "dynamodb": DynamoDB(), "cognito-idp": Cognito(), "ssm": SSM(),
            "scheduler": self.scheduler, "lambda": self.lam,
        })

    def tearDown(self):
        self.env.stop()
        site_backup._clients.clear()

    def stored(self, key):
        body = self.s3.bucket("backups")[key]
        return json.loads(gzip.decompress(body) if key.endswith(".gz") else body)

    def state(self, backup_id):
        return self.stored("state/%s.json" % backup_id)

    def archive(self, backup_id):
        """The members of the backup's archive: {name: (TarInfo, bytes)}."""
        body = self.s3.bucket("backups")[self.state(backup_id)["archive"]]
        with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
            return {member.name: (member, tar.extractfile(member).read()) for member in tar.getmembers()}

    def backup(self):
        result = site_backup.handler({"action": "scheduled"}, Context())
        return result["id"]

    def test_one_archive_holds_everything(self):
        with mock.patch.object(site_backup, "stamp", return_value="20261215T030000Z"):
            backup_id = self.backup()
        manifest = self.state(backup_id)
        self.assertEqual(manifest["status"], "done")
        self.assertEqual(manifest["archive"], "backups/site-v1.2.3-20261215T030000Z.tar.gz")
        self.assertNotIn("upload", manifest)
        self.assertEqual(manifest["bytes"], len(self.s3.bucket("backups")[manifest["archive"]]))
        self.assertEqual(manifest["counts"], {"table": 1, "users": 1, "ssm": 2, "files": 2, "files_bytes": 7})
        members = self.archive(backup_id)
        self.assertEqual(sorted(members), ["files/files/photos/a.jpg", "files/files/photos/b.pdf",
                                           "manifest.json", "ssm.json", "table.jsonl", "users.json"])
        self.assertEqual(json.loads(members["table.jsonl"][1].splitlines()[0])["sk"], {"S": "CAR#1"})
        users = json.loads(members["users.json"][1])
        self.assertEqual(users["users"][0]["Groups"], ["admins"])
        self.assertEqual(users["users"][0]["MFA"], ["SOFTWARE_TOKEN_MFA"])
        ssm = json.loads(members["ssm.json"][1])
        self.assertEqual({item["Name"]: item["Value"] for item in ssm["parameters"]},
                         {"/site/key": "secret", "/site/google/token": "token"})
        info, content = members["files/files/photos/a.jpg"]
        self.assertEqual(content, b"jpeg")
        self.assertEqual(info.pax_headers["SITEBACKUP.key"], "photos/a.jpg")
        self.assertEqual(info.pax_headers["SITEBACKUP.ContentType"], "image/jpeg")
        self.assertEqual(json.loads(info.pax_headers["SITEBACKUP.Metadata"]), {"owner": "a"})
        inside = json.loads(members["manifest.json"][1])
        self.assertEqual((inside["name"], inside["version"], inside["status"]), ("site", "v1.2.3", "done"))
        self.assertNotIn("lock.json", self.s3.bucket("backups"))
        self.assertEqual([key for key in self.s3.bucket("backups") if key.startswith("state/")], ["state/%s.json" % backup_id])

    def test_every_backup_is_full(self):
        first = self.backup()
        with mock.patch.object(site_backup, "stamp", return_value="20990101T000000Z"):
            second = self.backup()
        self.assertEqual(self.archive(first).keys(), self.archive(second).keys())
        # The second stands alone once the first is gone.
        site_backup.handler(request("DELETE", "/api/backups/%s" % first), None)
        self.assertIn("files/files/photos/a.jpg", self.archive(second))

    def test_a_long_backup_goes_on_in_a_new_invocation(self):
        big = os.urandom(6 * 1024 * 1024)
        self.s3.bucket("files-bucket").update({"photos/c.bin": big, "photos/d.bin": b"small"})
        backup_id = site_backup.start("manual")
        site_backup.run(backup_id, Context(left=1000))
        self.assertEqual(self.lam.calls[-1]["action"], "continue")
        self.assertEqual(self.state(backup_id)["status"], "running")
        invocations = 1
        while self.lam.calls and self.lam.calls[-1]["action"] == "continue":
            call = self.lam.calls.pop()
            left = iter([900_000] + [1000] * 10)
            context = Context()
            context.get_remaining_time_in_millis = lambda: next(left)
            site_backup.handler(call, context)
            invocations += 1
        self.assertGreater(invocations, 3)
        manifest = self.state(backup_id)
        self.assertEqual(manifest["status"], "done")
        self.assertEqual(manifest["counts"]["files"], 4)
        members = self.archive(backup_id)
        self.assertEqual(members["files/files/photos/c.bin"][1], big)
        self.assertEqual(members["files/files/photos/d.bin"][1], b"small")
        self.assertFalse([key for key in self.s3.bucket("backups") if key.endswith(".pending")])

    def test_a_failed_backup_drops_its_upload(self):
        backup_id = site_backup.start("manual")
        with mock.patch.object(site_backup, "add_object", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                site_backup.run(backup_id, Context())
        manifest = self.state(backup_id)
        self.assertEqual(manifest["status"], "failed")
        self.assertIn("boom", manifest["error"])
        self.assertEqual(self.s3.uploads, {})
        self.assertNotIn(manifest["archive"], self.s3.bucket("backups"))
        self.assertNotIn("lock.json", self.s3.bucket("backups"))

    def test_the_incremental_backups_go_after_a_full_one(self):
        old = {"backups/20261214T030000Z/manifest.json": b"{}", "backups/20261214T030000Z/files-0.jsonl.gz": b"",
               "blobs/files/abc/photos/a.jpg": b"jpeg"}
        self.s3.bucket("backups").update(old)
        self.backup()
        for key in old:
            self.assertNotIn(key, self.s3.bucket("backups"))

    def test_one_backup_at_a_time(self):
        first = site_backup.start("manual")
        self.assertIsNotNone(first)
        with mock.patch.object(site_backup, "stamp", return_value="20990101T000000Z"):
            self.assertIsNone(site_backup.start("manual"))
            answer = site_backup.handler(request("POST", "/api/backups"), None)
        self.assertEqual(answer["statusCode"], 409)

    def test_a_stale_lock_is_taken_over(self):
        first = site_backup.start("manual")
        lock = self.stored("lock.json")
        lock["heartbeat"] -= site_backup.STALE_SECONDS + 1
        self.s3.bucket("backups")["lock.json"] = json.dumps(lock).encode()
        with mock.patch.object(site_backup, "stamp", return_value="20990101T000000Z"):
            self.assertEqual(site_backup.start("manual"), "20990101T000000Z")
        self.assertEqual(self.state(first)["status"], "failed")
        self.assertEqual(list(self.s3.uploads.values())[0]["Key"], "backups/site-v1.2.3-20990101T000000Z.tar.gz")

    def test_retention_keeps_the_newest(self):
        ids = []
        for day in range(1, 6):
            with mock.patch.object(site_backup, "stamp", return_value="200001%02dT000000Z" % day):
                ids.append(self.backup())
        kept = [item["id"] for item in site_backup.manifests()]
        # One a day, Saturday 1 to Wednesday 5 January: the last 3 days, and
        # the newest of the week before, Sunday the 2nd; the 1st is in that
        # week too and goes.
        self.assertEqual(kept, ids[::-1][:3] + ["20000102T000000Z"])
        archives = sorted(key for key in self.s3.bucket("backups") if key.endswith(".tar.gz"))
        self.assertEqual(archives, ["backups/site-v1.2.3-%s.tar.gz" % backup_id for backup_id in sorted(kept)])

    def test_three_days_three_weeks_three_months(self):
        # A backup every day of 2026 at 03:00 UTC.
        start = site_backup.datetime(2026, 1, 1, 3, tzinfo=site_backup.timezone.utc)
        items = [{"id": site_backup.stamp(start + site_backup.timedelta(days=n)), "status": "done"} for n in range(365)]
        kept = site_backup.keep(items, dict(site_backup.DEFAULTS))
        self.assertEqual(sorted(kept, reverse=True), [
            "20261231T030000Z",  # Thursday: day, week and month
            "20261230T030000Z",  # day
            "20261229T030000Z",  # day
            "20261227T030000Z",  # Sunday: the end of the week before
            "20261220T030000Z",  # and of the one before that
            "20261130T030000Z",  # the last of November
            "20261031T030000Z",  # and of October
        ])
        self.assertEqual(kept["20261231T030000Z"], ["daily", "weekly", "monthly"])
        self.assertEqual(kept["20261227T030000Z"], ["weekly"])
        # The time zone of the settings says where a day ends.
        late = [{"id": "20261231T230000Z", "status": "done"}, {"id": "20261231T030000Z", "status": "done"}]
        conf = dict(site_backup.DEFAULTS, keep_hourly=0, keep_daily=1, keep_weekly=0, keep_monthly=0)
        self.assertEqual(list(site_backup.keep(late, conf)), ["20261231T230000Z"])
        # 23:00 UTC is already 1 January in Berlin: two days there, one in UTC.
        self.assertEqual(len(site_backup.keep(late, dict(conf, keep_daily=2))), 1)
        self.assertEqual(len(site_backup.keep(late, dict(conf, keep_daily=2, timezone="Europe/Berlin"))), 2)

    def test_hourly_backups_keep_the_last_hours(self):
        start = site_backup.datetime(2026, 12, 15, 0, tzinfo=site_backup.timezone.utc)
        items = [{"id": site_backup.stamp(start + site_backup.timedelta(hours=6 * n)), "status": "done"} for n in range(4)]
        kept = site_backup.keep(items, dict(site_backup.DEFAULTS, frequency="hourly"))
        self.assertEqual(sorted(kept, reverse=True), ["20261215T180000Z", "20261215T120000Z", "20261215T060000Z"])
        # Once a day, the same backups keep only the newest of the day.
        self.assertEqual(list(site_backup.keep(items, dict(site_backup.DEFAULTS))), ["20261215T180000Z"])

    def test_the_rules_follow_the_frequency(self):
        # A backup every day for a year, read as if they came weekly or monthly.
        start = site_backup.datetime(2026, 1, 1, 3, tzinfo=site_backup.timezone.utc)
        items = [{"id": site_backup.stamp(start + site_backup.timedelta(days=n)), "status": "done"} for n in range(365)]
        weekly = site_backup.keep(items, dict(site_backup.DEFAULTS, frequency="weekly"))
        self.assertEqual(sorted(weekly, reverse=True), ["20261231T030000Z", "20261227T030000Z", "20261220T030000Z",
                                                        "20261130T030000Z", "20261031T030000Z"])
        self.assertNotIn("daily", weekly["20261231T030000Z"])
        monthly = site_backup.keep(items, dict(site_backup.DEFAULTS, frequency="monthly"))
        self.assertEqual(monthly, {"20261231T030000Z": ["monthly"], "20261130T030000Z": ["monthly"], "20261031T030000Z": ["monthly"]})
        # Every month with no month kept keeps nothing: refused, whatever the days say.
        answer = site_backup.handler(request("PUT", "/api/backups/settings", {"frequency": "monthly", "keep_monthly": 0, "keep_daily": 5}), None)
        self.assertEqual(json.loads(answer["body"])["field"], "keep_monthly")

    def test_failed_backups_go_once_a_newer_is_done(self):
        with mock.patch.object(site_backup, "stamp", return_value="20990101T000000Z"):
            failed = site_backup.start("manual")
            site_backup.fail(failed, "boom")
            site_backup.release(failed)
        site_backup.prune()
        self.assertEqual([item["id"] for item in site_backup.manifests()], [failed])
        with mock.patch.object(site_backup, "stamp", return_value="20990102T000000Z"):
            done = self.backup()
        self.assertEqual([item["id"] for item in site_backup.manifests()], [done])

    def test_the_list_says_why_a_backup_stays(self):
        backup_id = self.backup()
        listed = json.loads(site_backup.handler(request("GET", "/api/backups"), None)["body"])
        self.assertEqual(listed["backups"][0]["id"], backup_id)
        self.assertEqual(listed["backups"][0]["keep"], ["daily", "weekly", "monthly"])

    def test_settings_rewrite_the_schedule(self):
        answer = site_backup.handler(request("PUT", "/api/backups/settings", {
            "frequency": "weekly", "weekday": "MON", "time": "04:30", "timezone": "Europe/Berlin", "keep_weekly": 5,
        }), None)
        self.assertEqual(answer["statusCode"], 200)
        update = self.scheduler.updates[-1]
        self.assertEqual(update["ScheduleExpression"], "cron(30 4 ? * MON *)")
        self.assertEqual(update["ScheduleExpressionTimezone"], "Europe/Berlin")
        self.assertEqual(update["State"], "ENABLED")
        self.assertEqual(update["Target"]["Arn"], "arn:fn")
        self.assertEqual(self.stored("settings.json")["keep_weekly"], 5)
        listed = json.loads(site_backup.handler(request("GET", "/api/backups"), None)["body"])
        self.assertEqual(listed["settings"]["weekday"], "MON")

    def test_expressions(self):
        base = dict(site_backup.DEFAULTS)
        self.assertEqual(site_backup.expression({**base, "frequency": "daily", "time": "03:15"}), "cron(15 3 * * ? *)")
        self.assertEqual(site_backup.expression({**base, "frequency": "hourly", "hours": 6, "time": "09:00"}), "cron(0 3/6 * * ? *)")
        self.assertEqual(site_backup.expression({**base, "frequency": "monthly", "day": 28, "time": "00:00"}), "cron(0 0 28 * ? *)")

    def test_bad_settings_are_refused(self):
        for body, field in (({"frequency": "yearly"}, "frequency"), ({"time": "25:00"}, "time"),
                            ({"keep_monthly": 101}, "keep_monthly"), ({"keep_daily": True}, "keep_daily"),
                            ({"keep_hourly": 0, "keep_daily": 0, "keep_weekly": 0, "keep_monthly": 0}, "keep_daily"), ({"hours": 5}, "hours"),
                            ({"timezone": "Nowhere/Land"}, "timezone"), ({"enabled": "yes"}, "enabled")):
            answer = site_backup.handler(request("PUT", "/api/backups/settings", body), None)
            self.assertEqual(answer["statusCode"], 400, body)
            self.assertEqual(json.loads(answer["body"])["field"], field)
        self.assertNotIn("settings.json", self.s3.bucket("backups"))

    def test_turning_off_disables_the_schedule(self):
        site_backup.handler(request("PUT", "/api/backups/settings", {"enabled": False}), None)
        self.assertEqual(self.scheduler.updates[-1]["State"], "DISABLED")

    def test_only_administrators(self):
        for method, path in (("GET", "/api/backups"), ("POST", "/api/backups"), ("PUT", "/api/backups/settings"),
                             ("GET", "/api/backups/20261215T030000Z/download")):
            answer = site_backup.handler(request(method, path, {}, admin=False), None)
            self.assertEqual(answer["statusCode"], 403)

    def test_the_one_user_of_a_site_without_groups(self):
        with mock.patch.dict(os.environ, {"ADMIN_GROUP": "", "ADMIN_EMAIL": "A@example.com"}):
            self.assertEqual(site_backup.handler(request("GET", "/api/backups", admin=False), None)["statusCode"], 200)
            other = request("GET", "/api/backups", admin=False)
            other["requestContext"]["authorizer"]["jwt"]["claims"]["email"] = "b@example.com"
            self.assertEqual(site_backup.handler(other, None)["statusCode"], 403)

    def test_manual_backup_download_and_delete(self):
        answer = site_backup.handler(request("POST", "/api/backups"), None)
        self.assertEqual(answer["statusCode"], 202)
        backup_id = json.loads(answer["body"])["id"]
        self.assertEqual(self.lam.calls[-1], {"action": "run", "id": backup_id})
        site_backup.handler(self.lam.calls[-1], Context())
        listed = json.loads(site_backup.handler(request("GET", "/api/backups"), None)["body"])
        self.assertEqual([item["id"] for item in listed["backups"]], [backup_id])
        self.assertEqual(listed["backups"][0]["version"], "v1.2.3")
        self.assertEqual(listed["backups"][0]["archive"], "site-v1.2.3-%s.tar.gz" % backup_id)
        self.assertEqual(listed["version"], "v1.2.3")
        self.assertEqual(listed["contents"]["files"], ["files"])
        answer = site_backup.handler(request("GET", "/api/backups/%s/download" % backup_id), None)
        self.assertEqual(answer["statusCode"], 200)
        link = json.loads(answer["body"])
        self.assertEqual(link["name"], "site-v1.2.3-%s.tar.gz" % backup_id)
        self.assertIn("/backups/site-v1.2.3-%s.tar.gz" % backup_id, link["url"])
        self.assertEqual(site_backup.handler(request("GET", "/api/backups/20000101T000000Z/download"), None)["statusCode"], 404)
        answer = site_backup.handler(request("DELETE", "/api/backups/%s" % backup_id), None)
        self.assertEqual(answer["statusCode"], 200)
        self.assertEqual([key for key in self.s3.bucket("backups") if not key == "settings.json"], [])

    def test_without_files_or_parameters(self):
        with mock.patch.dict(os.environ, {"FILE_BUCKETS": "{}", "SSM_PATH": ""}):
            backup_id = self.backup()
        manifest = self.state(backup_id)
        self.assertEqual(manifest["status"], "done")
        self.assertEqual(manifest["parts"]["files"], [])
        self.assertNotIn("ssm", manifest["parts"])
        self.assertEqual(sorted(self.archive(backup_id)), ["manifest.json", "table.jsonl", "users.json"])

    def test_the_name_without_site_name(self):
        with mock.patch.dict(os.environ, {"SITE_NAME": "", "BACKUP_BUCKET": "wiki-backups-123456789012", "APP_VERSION": ""}):
            self.assertEqual(site_backup.archive_name("20261215T030000Z"), "wiki-unknown-20261215T030000Z.tar.gz")


if __name__ == "__main__":
    unittest.main()
