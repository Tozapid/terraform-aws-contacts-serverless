"""Tests of site_backup.py with in-memory stand-ins for the AWS clients.

The same file is in every *-serverless module, like site_backup.py.
"""

import gzip
import hashlib
import io
import json
import os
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
        return {"Body": io.BytesIO(self.bucket(Bucket)[Key])}

    def delete_object(self, Bucket, Key):
        self.bucket(Bucket).pop(Key, None)

    def delete_objects(self, Bucket, Delete):
        for item in Delete["Objects"]:
            self.bucket(Bucket).pop(item["Key"], None)

    def copy(self, source, Bucket, Key):
        self.bucket(Bucket)[Key] = self.bucket(source["Bucket"])[source["Key"]]

    def listing(self, Bucket, Prefix=""):
        return [{"Key": key, "ETag": '"%s"' % hashlib.md5(body).hexdigest(), "Size": len(body)}
                for key, body in sorted(self.bucket(Bucket).items()) if key.startswith(Prefix)]

    def list_objects_v2(self, Bucket, MaxKeys=1000, ContinuationToken=None, Prefix=""):
        items = self.listing(Bucket, Prefix)
        start = int(ContinuationToken or 0)
        page = {"Contents": items[start:start + MaxKeys]}
        if start + MaxKeys < len(items):
            page["NextContinuationToken"] = str(start + MaxKeys)
        return page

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

    def backup(self):
        result = site_backup.handler({"action": "scheduled"}, Context())
        return result["id"]

    def test_backup_holds_everything(self):
        backup_id = self.backup()
        manifest = self.stored("backups/%s/manifest.json" % backup_id)
        self.assertEqual(manifest["status"], "done")
        self.assertEqual(manifest["version"], "v1.2.3")
        self.assertEqual(manifest["counts"]["table"], 1)
        self.assertEqual(manifest["counts"]["users"], 1)
        self.assertEqual(manifest["counts"]["ssm"], 2)
        self.assertEqual(manifest["counts"]["files"], 2)
        table = gzip.decompress(self.s3.bucket("backups")["backups/%s/table.jsonl.gz" % backup_id]).decode().splitlines()
        self.assertEqual(json.loads(table[0])["sk"], {"S": "CAR#1"})
        users = self.stored("backups/%s/users.json.gz" % backup_id)
        self.assertEqual(users["users"][0]["Groups"], ["admins"])
        self.assertEqual(users["users"][0]["MFA"], ["SOFTWARE_TOKEN_MFA"])
        ssm = self.stored("backups/%s/ssm.json.gz" % backup_id)
        self.assertEqual({item["Name"]: item["Value"] for item in ssm["parameters"]},
                         {"/site/key": "secret", "/site/google/token": "token"})
        files = self.stored("backups/%s/files-0.jsonl.gz" % backup_id)
        for item in files:
            blob = site_backup.blob_key(item["b"], item["e"], item["k"])
            self.assertEqual(self.s3.bucket("backups")[blob], self.s3.bucket("files-bucket")[item["k"]])
        self.assertNotIn("lock.json", self.s3.bucket("backups"))

    def test_unchanged_files_are_not_copied_again(self):
        self.backup()
        copies = []
        original = self.s3.copy
        self.s3.copy = lambda source, Bucket, Key: (copies.append(Key), original(source, Bucket, Key))
        with mock.patch.object(site_backup, "stamp", return_value="20990101T000000Z"):
            self.backup()
        self.assertEqual(copies, [])
        self.s3.bucket("files-bucket")["photos/a.jpg"] = b"new jpeg"
        with mock.patch.object(site_backup, "stamp", return_value="20990102T000000Z"):
            self.backup()
        self.assertEqual(len(copies), 1)

    def test_a_long_backup_goes_on_in_a_new_invocation(self):
        with mock.patch.object(site_backup, "PART_FILES", 1):
            backup_id = site_backup.start("manual")
            site_backup.run(backup_id, Context(left=1000))
            self.assertEqual(self.lam.calls[-1]["action"], "continue")
            self.assertEqual(self.stored("backups/%s/manifest.json" % backup_id)["status"], "running")
            while self.lam.calls and self.lam.calls[-1]["action"] == "continue":
                call = self.lam.calls.pop()
                site_backup.handler(call, Context(left=1000))
        manifest = self.stored("backups/%s/manifest.json" % backup_id)
        self.assertEqual(manifest["status"], "done")
        self.assertEqual(manifest["counts"]["files"], 2)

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
        self.assertEqual(self.stored("backups/%s/manifest.json" % first)["status"], "failed")

    def test_retention_keeps_the_newest_and_drops_unused_blobs(self):
        ids = []
        for day in range(1, 6):
            self.s3.bucket("files-bucket")["photos/a.jpg"] = b"jpeg %d" % day
            with mock.patch.object(site_backup, "stamp", return_value="200001%02dT000000Z" % day):
                ids.append(self.backup())
        kept = [item["id"] for item in site_backup.manifests()]
        # Everything is older than 30 days: only keep_min (3) stay.
        self.assertEqual(kept, ids[:-3:-1] + [ids[-3]])
        blobs = [key for key in self.s3.bucket("backups") if key.startswith("blobs/files/") and key.endswith("photos/a.jpg")]
        self.assertEqual(len(blobs), 3)

    def test_settings_rewrite_the_schedule(self):
        answer = site_backup.handler(request("PUT", "/api/backups/settings", {
            "frequency": "weekly", "weekday": "MON", "time": "04:30", "timezone": "Europe/Berlin", "retention_days": 14,
        }), None)
        self.assertEqual(answer["statusCode"], 200)
        update = self.scheduler.updates[-1]
        self.assertEqual(update["ScheduleExpression"], "cron(30 4 ? * MON *)")
        self.assertEqual(update["ScheduleExpressionTimezone"], "Europe/Berlin")
        self.assertEqual(update["State"], "ENABLED")
        self.assertEqual(update["Target"]["Arn"], "arn:fn")
        self.assertEqual(self.stored("settings.json")["retention_days"], 14)
        listed = json.loads(site_backup.handler(request("GET", "/api/backups"), None)["body"])
        self.assertEqual(listed["settings"]["weekday"], "MON")

    def test_expressions(self):
        base = dict(site_backup.DEFAULTS)
        self.assertEqual(site_backup.expression({**base, "frequency": "daily", "time": "03:15"}), "cron(15 3 * * ? *)")
        self.assertEqual(site_backup.expression({**base, "frequency": "hourly", "hours": 6, "time": "09:00"}), "cron(0 3/6 * * ? *)")
        self.assertEqual(site_backup.expression({**base, "frequency": "monthly", "day": 28, "time": "00:00"}), "cron(0 0 28 * ? *)")

    def test_bad_settings_are_refused(self):
        for body, field in (({"frequency": "yearly"}, "frequency"), ({"time": "25:00"}, "time"),
                            ({"retention_days": 0}, "retention_days"), ({"hours": 5}, "hours"),
                            ({"timezone": "Nowhere/Land"}, "timezone"), ({"enabled": "yes"}, "enabled")):
            answer = site_backup.handler(request("PUT", "/api/backups/settings", body), None)
            self.assertEqual(answer["statusCode"], 400, body)
            self.assertEqual(json.loads(answer["body"])["field"], field)
        self.assertNotIn("settings.json", self.s3.bucket("backups"))

    def test_turning_off_disables_the_schedule(self):
        site_backup.handler(request("PUT", "/api/backups/settings", {"enabled": False}), None)
        self.assertEqual(self.scheduler.updates[-1]["State"], "DISABLED")

    def test_only_administrators(self):
        for method, path in (("GET", "/api/backups"), ("POST", "/api/backups"), ("PUT", "/api/backups/settings")):
            answer = site_backup.handler(request(method, path, {}, admin=False), None)
            self.assertEqual(answer["statusCode"], 403)

    def test_the_one_user_of_a_site_without_groups(self):
        with mock.patch.dict(os.environ, {"ADMIN_GROUP": "", "ADMIN_EMAIL": "A@example.com"}):
            self.assertEqual(site_backup.handler(request("GET", "/api/backups", admin=False), None)["statusCode"], 200)
            other = request("GET", "/api/backups", admin=False)
            other["requestContext"]["authorizer"]["jwt"]["claims"]["email"] = "b@example.com"
            self.assertEqual(site_backup.handler(other, None)["statusCode"], 403)

    def test_manual_backup_and_delete(self):
        answer = site_backup.handler(request("POST", "/api/backups"), None)
        self.assertEqual(answer["statusCode"], 202)
        backup_id = json.loads(answer["body"])["id"]
        self.assertEqual(self.lam.calls[-1], {"action": "run", "id": backup_id})
        site_backup.handler(self.lam.calls[-1], Context())
        listed = json.loads(site_backup.handler(request("GET", "/api/backups"), None)["body"])
        self.assertEqual([item["id"] for item in listed["backups"]], [backup_id])
        self.assertEqual(listed["backups"][0]["version"], "v1.2.3")
        self.assertEqual(listed["version"], "v1.2.3")
        self.assertEqual(listed["contents"]["files"], ["files"])
        answer = site_backup.handler(request("DELETE", "/api/backups/%s" % backup_id), None)
        self.assertEqual(answer["statusCode"], 200)
        self.assertEqual([key for key in self.s3.bucket("backups") if not key == "settings.json"], [])

    def test_without_files_or_parameters(self):
        with mock.patch.dict(os.environ, {"FILE_BUCKETS": "{}", "SSM_PATH": ""}):
            backup_id = self.backup()
        manifest = self.stored("backups/%s/manifest.json" % backup_id)
        self.assertEqual(manifest["status"], "done")
        self.assertFalse(manifest["parts"]["files"])
        self.assertNotIn("ssm", manifest["parts"])


if __name__ == "__main__":
    unittest.main()
