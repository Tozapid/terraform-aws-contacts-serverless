#!/usr/bin/env python3
"""Puts a backup of lambda/site_backup.py back, run by hand.

The same file is in every *-serverless module. It needs Python 3 with boto3
and AWS credentials of the account (an administrator, or a role that may
read the backup bucket and write what is restored).

  # the backups in the bucket
  restore_backup.py --bucket <name>-backups-<account> --list

  # what a restore would do, without doing it
  restore_backup.py --bucket ... --backup latest --table <table> --dry-run

  # the table, the files, the parameters and the users of one backup
  restore_backup.py --bucket ... --backup 20261214T030000Z \\
      --table <table> --files files=<files bucket> --ssm --pool <user pool id>

  # an archive downloaded before (Settings → Backups → Download)
  restore_backup.py --archive <name>-<version>-<id>.tar.gz --table <table>

Each backup is one archive, <name>-<version>-<id>.tar.gz, that holds the
whole site; it names the version of the module it was made by: put it back
into that version, or a newer one, whose code reads the older records.

Only what is named is restored. The table and the files are written over
the items and objects of the same key; --wipe first deletes the items of the
table that the backup does not have. Parameters are overwritten. Users that
already exist are left as they are; new ones get Cognito's invitation with a
temporary password (--suppress-invitations: no mail, an administrator sets
the password), since Cognito gives no passwords and no two-factor secrets:
those users set them again.
"""

import argparse
import hashlib
import json
import re
import sys
import tarfile
import tempfile

import boto3
from botocore.exceptions import ClientError

PAX = "SITEBACKUP."
KEPT_HEADERS = ("ContentType", "CacheControl", "ContentDisposition", "ContentEncoding", "ContentLanguage")


def states(s3, bucket):
    """The state of every backup in the bucket, newest first."""
    found = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="state/"):
        for item in page.get("Contents", []):
            if re.fullmatch(r"state/\d{8}T\d{6}Z\.json", item["Key"]):
                found.append(item["Key"])
    return [json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read()) for key in sorted(found, reverse=True)]


def show(s3, bucket):
    for item in states(s3, bucket):
        counts = ", ".join("%s %s" % pair for pair in sorted(item.get("counts", {}).items()))
        name = (item.get("archive") or "").rsplit("/", 1)[-1]
        print(item["id"], item.get("status"), item.get("version") or "?", item.get("trigger") or "", name, counts, item.get("error") or "")


class Backup:
    """The members of one archive, read from a local copy."""

    def __init__(self, path):
        self.tar = tarfile.open(path, mode="r:gz")
        self.members = self.tar.getmembers()
        self.names = {member.name: member for member in self.members}
        self.manifest = json.loads(self.read("manifest.json"))

    def read(self, name):
        if name not in self.names:
            raise SystemExit("the archive has no %s" % name)
        return self.tar.extractfile(self.names[name]).read()

    def files(self):
        """(name, key, member) of each file of the buckets."""
        for member in self.members:
            if member.isfile() and member.name.startswith("files/"):
                pax = member.pax_headers
                name = pax.get(PAX + "bucket") or member.name.split("/")[1]
                key = pax.get(PAX + "key") or member.name.split("/", 2)[2]
                yield name, key, member


def restore_table(session, backup, table, wipe, dry):
    dynamodb = session.client("dynamodb")
    items = [json.loads(line) for line in backup.read("table.jsonl").decode().splitlines() if line]
    key_names = [part["AttributeName"] for part in dynamodb.describe_table(TableName=table)["Table"]["KeySchema"]]
    print("table %s: %d items" % (table, len(items)))
    if wipe:
        wanted = {json.dumps([item[name] for name in key_names], sort_keys=True) for item in items}
        stale = []
        for page in dynamodb.get_paginator("scan").paginate(TableName=table, ProjectionExpression=", ".join("#k%d" % index for index in range(len(key_names))),
                                                             ExpressionAttributeNames={"#k%d" % index: name for index, name in enumerate(key_names)}):
            for item in page.get("Items", []):
                if json.dumps([item[name] for name in key_names], sort_keys=True) not in wanted:
                    stale.append({name: item[name] for name in key_names})
        print("table %s: %d items not in the backup %s" % (table, len(stale), "would be deleted" if dry else "deleted"))
        if not dry:
            write(dynamodb, table, [{"DeleteRequest": {"Key": key}} for key in stale])
    if not dry:
        write(dynamodb, table, [{"PutRequest": {"Item": item}} for item in items])


def write(dynamodb, table, requests):
    for start in range(0, len(requests), 25):
        pending = {table: requests[start:start + 25]}
        while pending:
            pending = dynamodb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or {}


def restore_files(s3, backup, targets, dry):
    for name, key, member in backup.files():
        target = targets.get(name)
        if not target:
            continue
        with tempfile.TemporaryFile() as content:
            digest = hashlib.md5()
            source = backup.tar.extractfile(member)
            for chunk in iter(lambda: source.read(8 * 1024 * 1024), b""):
                digest.update(chunk)
                content.write(chunk)
            try:
                same = s3.head_object(Bucket=target, Key=key)["ETag"].strip('"') == digest.hexdigest()
            except ClientError:
                same = False
            if same:
                continue
            print("file %s/%s%s" % (target, key, " (dry run)" if dry else ""))
            if dry:
                continue
            pax = member.pax_headers
            extra = {header: pax[PAX + header] for header in KEPT_HEADERS if pax.get(PAX + header)}
            if pax.get(PAX + "Metadata"):
                extra["Metadata"] = json.loads(pax[PAX + "Metadata"])
            content.seek(0)
            s3.upload_fileobj(content, target, key, ExtraArgs=extra)


def restore_parameters(session, backup, dry):
    ssm = session.client("ssm")
    for item in json.loads(backup.read("ssm.json"))["parameters"]:
        print("parameter %s%s" % (item["Name"], " (dry run)" if dry else ""))
        if not dry:
            ssm.put_parameter(Name=item["Name"], Type=item["Type"], Value=item["Value"], Overwrite=True)


def restore_users(session, backup, pool, suppress, dry):
    cognito = session.client("cognito-idp")
    data = json.loads(backup.read("users.json"))
    existing_groups = set()
    for page in cognito.get_paginator("list_groups").paginate(UserPoolId=pool):
        existing_groups |= {group["GroupName"] for group in page.get("Groups", [])}
    for group in data["groups"]:
        if group["GroupName"] not in existing_groups:
            print("group %s%s" % (group["GroupName"], " (dry run)" if dry else ""))
            if not dry:
                cognito.create_group(UserPoolId=pool, **group)
    for user in data["users"]:
        attributes = {name: value for name, value in user["Attributes"].items() if name != "sub"}
        try:
            cognito.admin_get_user(UserPoolId=pool, Username=user["Username"])
            print("user %s exists, left as it is" % attributes.get("email", user["Username"]))
            continue
        except ClientError as error:
            if error.response["Error"]["Code"] != "UserNotFoundException":
                raise
        print("user %s%s" % (attributes.get("email", user["Username"]), " (dry run)" if dry else ""))
        if dry:
            continue
        args = {"UserPoolId": pool, "Username": attributes.get("email", user["Username"]),
                "UserAttributes": [{"Name": name, "Value": value} for name, value in attributes.items()]}
        if suppress:
            args["MessageAction"] = "SUPPRESS"
        else:
            args["DesiredDeliveryMediums"] = ["EMAIL"]
        created = cognito.admin_create_user(**args)["User"]["Username"]
        for group in user["Groups"]:
            cognito.admin_add_user_to_group(UserPoolId=pool, Username=created, GroupName=group)
        if not user.get("Enabled", True):
            cognito.admin_disable_user(UserPoolId=pool, Username=created)


def download(s3, bucket, wanted, parser, into):
    """The archive of the backup wanted (an id or latest), into a file."""
    found = states(s3, bucket)
    if wanted == "latest":
        found = [item for item in found if item.get("status") == "done"][:1]
        if not found:
            parser.error("no finished backup in %s" % bucket)
    else:
        found = [item for item in found if item["id"] == wanted]
        if not found:
            parser.error("no backup %s in %s" % (wanted, bucket))
    if found[0].get("status") != "done":
        parser.error("backup %s is %s, not done" % (found[0]["id"], found[0].get("status")))
    print("downloading %s" % found[0]["archive"])
    s3.download_fileobj(bucket, found[0]["archive"], into)
    into.flush()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bucket", help="the backup bucket")
    parser.add_argument("--region", help="its region; the default of the AWS profile otherwise")
    parser.add_argument("--profile", help="the AWS profile")
    parser.add_argument("--list", action="store_true", help="list the backups and stop")
    parser.add_argument("--backup", help="the id of the backup in --bucket, or latest")
    parser.add_argument("--archive", help="an archive on this computer, in place of --bucket and --backup")
    parser.add_argument("--table", help="restore the items into this DynamoDB table")
    parser.add_argument("--wipe", action="store_true", help="with --table: first delete the items the backup does not have")
    parser.add_argument("--files", action="append", default=[], metavar="NAME=BUCKET", help="restore the files of NAME into BUCKET; repeat for each")
    parser.add_argument("--ssm", action="store_true", help="restore the SSM parameters")
    parser.add_argument("--pool", help="restore the users and groups into this Cognito user pool")
    parser.add_argument("--suppress-invitations", action="store_true", help="with --pool: make the users without Cognito's invitation mail")
    parser.add_argument("--dry-run", action="store_true", help="show what would be restored")
    args = parser.parse_args(argv)

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    s3 = session.client("s3")
    if args.list:
        if not args.bucket:
            parser.error("--list needs --bucket")
        show(s3, args.bucket)
        return 0
    targets = dict(item.split("=", 1) for item in args.files)
    if not (args.table or targets or args.ssm or args.pool):
        parser.error("name what to restore: --table, --files, --ssm, --pool")
    with tempfile.NamedTemporaryFile(suffix=".tar.gz") as local:
        if args.archive:
            path = args.archive
        elif args.bucket and args.backup:
            download(s3, args.bucket, args.backup, parser, local)
            path = local.name
        else:
            parser.error("--bucket with --backup, or --archive (or --list)")
        backup = Backup(path)
        info = backup.manifest
        print("backup %s of %s, version %s, started %s" % (info.get("id"), info.get("name") or "?", info.get("version") or "?", info.get("started")))
        if args.table:
            restore_table(session, backup, args.table, args.wipe, args.dry_run)
        if targets:
            restore_files(s3, backup, targets, args.dry_run)
        if args.ssm:
            restore_parameters(session, backup, args.dry_run)
        if args.pool:
            restore_users(session, backup, args.pool, args.suppress_invitations, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
