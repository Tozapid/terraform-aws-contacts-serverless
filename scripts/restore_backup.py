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

Each backup names the version of the module it was made by: put it back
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
import gzip
import json
import re
import sys

import boto3
from botocore.exceptions import ClientError


def read(s3, bucket, key):
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    if key.endswith(".gz"):
        body = gzip.decompress(body)
    return body


def backups(s3, bucket):
    ids = set()
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="backups/", Delimiter="/"):
        for prefix in page.get("CommonPrefixes", []):
            ids.add(prefix["Prefix"].split("/")[1])
    return sorted(ids, reverse=True)


def manifest(s3, bucket, backup_id):
    return json.loads(read(s3, bucket, "backups/%s/manifest.json" % backup_id))


def show(s3, bucket):
    for backup_id in backups(s3, bucket):
        try:
            item = manifest(s3, bucket, backup_id)
        except ClientError:
            print(backup_id, "no manifest")
            continue
        counts = ", ".join("%s %s" % pair for pair in sorted(item.get("counts", {}).items()))
        print(backup_id, item.get("status"), item.get("version") or "?", item.get("trigger") or "", counts, item.get("error") or "")


def restore_table(session, s3, bucket, backup_id, table, wipe, dry):
    dynamodb = session.client("dynamodb")
    lines = read(s3, bucket, "backups/%s/table.jsonl.gz" % backup_id).decode().splitlines()
    items = [json.loads(line) for line in lines if line]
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


def restore_files(s3, bucket, backup_id, targets, dry):
    keys = sorted(key for key in list_keys(s3, bucket, "backups/%s/" % backup_id) if re.search(r"/files-\d+\.jsonl\.gz$", key))
    for key in keys:
        for item in json.loads(read(s3, bucket, key)):
            target = targets.get(item["b"])
            if not target:
                continue
            try:
                same = s3.head_object(Bucket=target, Key=item["k"])["ETag"].strip('"') == item["e"]
            except ClientError:
                same = False
            if same:
                continue
            print("file %s/%s%s" % (target, item["k"], " (dry run)" if dry else ""))
            if not dry:
                s3.copy({"Bucket": bucket, "Key": "blobs/%s/%s/%s" % (item["b"], item["e"], item["k"])}, target, item["k"])


def list_keys(s3, bucket, prefix):
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            yield item["Key"]


def restore_parameters(session, s3, bucket, backup_id, dry):
    ssm = session.client("ssm")
    data = json.loads(read(s3, bucket, "backups/%s/ssm.json.gz" % backup_id))
    for item in data["parameters"]:
        print("parameter %s%s" % (item["Name"], " (dry run)" if dry else ""))
        if not dry:
            ssm.put_parameter(Name=item["Name"], Type=item["Type"], Value=item["Value"], Overwrite=True)


def restore_users(session, s3, bucket, backup_id, pool, suppress, dry):
    cognito = session.client("cognito-idp")
    data = json.loads(read(s3, bucket, "backups/%s/users.json.gz" % backup_id))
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bucket", required=True, help="the backup bucket")
    parser.add_argument("--region", help="its region; the default of the AWS profile otherwise")
    parser.add_argument("--profile", help="the AWS profile")
    parser.add_argument("--list", action="store_true", help="list the backups and stop")
    parser.add_argument("--backup", help="the id of the backup, or latest")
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
        show(s3, args.bucket)
        return 0
    if not args.backup:
        parser.error("--backup is needed (or --list)")
    backup_id = args.backup
    if backup_id == "latest":
        done = [item for item in backups(s3, args.bucket) if manifest(s3, args.bucket, item).get("status") == "done"]
        if not done:
            parser.error("no finished backup in %s" % args.bucket)
        backup_id = done[0]
    info = manifest(s3, args.bucket, backup_id)
    if info.get("status") != "done":
        parser.error("backup %s is %s, not done" % (backup_id, info.get("status")))
    print("backup %s of version %s, started %s" % (backup_id, info.get("version") or "?", info.get("started")))
    targets = dict(item.split("=", 1) for item in args.files)
    if not (args.table or targets or args.ssm or args.pool):
        parser.error("name what to restore: --table, --files, --ssm, --pool")
    if args.table:
        restore_table(session, s3, args.bucket, backup_id, args.table, args.wipe, args.dry_run)
    if targets:
        restore_files(s3, args.bucket, backup_id, targets, args.dry_run)
    if args.ssm:
        restore_parameters(session, s3, args.bucket, backup_id, args.dry_run)
    if args.pool:
        restore_users(session, s3, args.bucket, backup_id, args.pool, args.suppress_invitations, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
