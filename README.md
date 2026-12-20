# Contacts

An address book of your own, running serverless on AWS: every field of Apple Contacts and Google Contacts, the full history of each card, search across every field, groups, family relations, duplicates, and sync both ways with iPhone, Mac, Android, Thunderbird and Outlook over CardDAV, with Google Contacts and with iCloud. The address book is the source of truth: it keeps every field, and a card changed on both sides keeps its version here.

Everything is Terraform and AWS managed services: no servers, nothing running between requests and syncs, so an installation costs cents a month (see [Cost](#cost)).

## Why

**A history of changes you can read.** Apps on a phone get full access to the contacts, and they rewrite the cards their own way: dates and phone numbers in another format, advertising added to a note, now and then an important entry lost. Here every change is a version of the whole card with where it came from — the page, an import, a device over CardDAV (by its name), Google or iCloud. The sync log shows what changed where, and any version, or a deleted card, comes back with one click.

**A birthday calendar without unwanted greetings.** Not everyone in an address book is someone to congratulate, and their entries still must not be deleted. One checkbox by the birthday, or by any other date, takes it out of the calendars of Google and Apple; the date stays on the card and goes to the devices as a plain labelled date.

**Contacts that stay off the phones.** A card marked hidden stays in the address book with its history, and the sync takes it off Google, iCloud and the CardDAV devices; with the mark off, it goes back to them.

**No third-party apps.** Every sync runs in the cloud. iPhone, iPad and Mac add the address book as their own CardDAV account (or get it through iCloud); Android and Gmail get the contacts through Google Contacts. The address book is the source of truth: it keeps every field, and a card changed on both sides keeps its version here.

## Demo

**<https://d1x6hytqipiz4r.cloudfront.net>**

The demo is **static files**: the real page of [`web/`](web) with no server behind it, so nothing has to wake up and no sign-in is asked. Create, edit, delete and restore cards, read and restore their history, search (also in the history), merge the duplicates, change groups, look at the family graph, leave a draft and find it after a reload, add photos, import a vCard file and export the book: the answers of the API are made in your browser ([`demo/web/api.js`](demo/web/api.js)) over the made-up examples of [`seed/seed.json`](seed/seed.json). **The sync is only shown**: Google, iCloud and the devices appear connected, with a sync log of examples, but nothing is behind them; the reminders are kept and no mail is sent. What you change stays in your browser; **Start over** at the bottom of the page brings the examples back. Every section of the settings is there to look at and click through: the password, two-factor authentication and the backups, the users and the accounts of Google and iCloud answer "Not available in the demo" to a change.

## Features

- **Cards** with every field of Apple and Google: name with pronunciation, maiden name, nickname, "file as", pronouns, work, phones, emails, addresses, websites, birthday (the year may be left out), dates, related people, messengers, social profiles, custom fields, favourites, notes and a photo (from a file or pasted from the clipboard, shrunk to 1024 points by the browser, opened full size on a click). The editor shows the fields an address book usually has (name, company and title, phones, emails, addresses, birthday, notes); the others are a click away in "Add field" and show by themselves once they have a value, or at once when the book fills them often (in a fifth of the 100 cards changed last).
- **List** sorted by last name, by first name or by the last change.
- **Keyboard shortcuts**: ⌘↩ / Ctrl+Enter saves the card being edited; ⌘K or / searches, N new contact, E edit, H history, C calendar, ? the list.
- **Calendar** of every birthday and date by month, the ones Google and Apple show and the ones kept out of their calendars apart.
- **History**: every create, save, delete, restore, import and sync keeps the whole card; the differences between versions, a restore of any version.
- **Trash** in Settings: deleted cards as they were, searched across every field, restored with one click or deleted for good with their history.
- **Search** across every field as you type, phone numbers by their digits, in the other keyboard layout too (`Jkmuf` finds "Ольга"); a switch searches the history and the deleted cards.
- **Drafts** kept on the server: an unsaved edit comes back after a reload or on another device.
- **Duplicates** by a shared phone, a shared email or the same name; a merge keeps one card, fills it from the others and moves them to the trash, so it can be undone.
- **Groups** as Apple keeps them, with a page per group, and the smart group "No group"; **family relations** in your own words that link cards, and a family graph.
- **Dates kept out of the calendars**: a birthday goes to Google and the devices as a plain date labelled "Birthday (not in calendar)", and any other date as "Anniversary (not in calendar)" and the like (in Google a custom field, not an event), so no calendar shows them.
- **Hidden cards and groups**: kept only here; the sync deletes them from Google, iCloud and the devices, and sends them again when they are shown. A hidden group takes its members with it, and a card added to it.
- **vCard** 2.1, 3.0 and 4.0, in and out, with Apple's labels and the photos.
- **Export** in Settings: every card as one vCard file, or the whole address book as a ZIP archive: the cards as vCard and with every field (JSON), every version of every card, the trash, the groups, drafts, the sync log and all the photos.
- **Sync**: CardDAV for Apple Contacts, Thunderbird, Android (DAVx⁵) and Outlook (CalDav Synchronizer), with an app password per device and a profile for iPhone, iPad and Mac; Google Contacts through the People API; iCloud Contacts through its CardDAV server with an app-specific password. A sync log tells what changed where, and a sync with Google or iCloud that fails mails its user (production only).
- **Account**: two-factor authentication (TOTP), password change; English, Russian, French and Italian; administrators invite and manage the users.

## How it works

```mermaid
flowchart LR
  B[Browser] --> CF[CloudFront]
  CF -->|page| WEB[(S3: page)]
  CF -->|/photos/*, signed cookie| PH[(S3: photos)]
  CF -->|/api/*| API[API Gateway] --> L[Lambda: API]
  B -->|sign in| COG[Cognito]
  D[iPhone, Mac, Thunderbird] -->|CardDAV| DAV[API Gateway: dav domain] --> LD[Lambda: CardDAV]
  EB[EventBridge Scheduler] --> LG[Lambda: Google sync] <--> G[People API]
  EB --> LI[Lambda: iCloud sync] <--> I[contacts.icloud.com]
  L & LD & LG & LI <--> DB[(DynamoDB)]
```

| Part | Service |
| --- | --- |
| Page | S3 + CloudFront, on its own domain or on the `*.cloudfront.net` address |
| Sign-in | Cognito user pool, no self sign-up, optional TOTP; group `admins` |
| API | API Gateway HTTP API with a Cognito JWT authorizer, Lambda `lambda/contacts.py` (Python, arm64) |
| Data | DynamoDB on demand, one table, a partition per user: cards, versions, the trash, drafts, groups, app passwords, sync state and log |
| Photos | a private S3 bucket under `photos/<user>/`, served by CloudFront with signed cookies for that prefix only |
| CardDAV | `lambda/carddav.py` on an HTTP API of its own (`dav_domain_name`): CloudFront does not pass `PROPFIND` and `REPORT` |
| Google | `lambda/google_sync.py`, EventBridge Scheduler every `google_sync_minutes` |
| iCloud | `lambda/icloud_sync.py`, a CardDAV client of iCloud, EventBridge Scheduler every `icloud_sync_minutes` |
| Notifications | `lambda/notifications.py`, EventBridge Scheduler every hour, mails through SES (production with `sender_address`) |
| Full export | `export.tf`, `lambda/export.py`: the function `<name>-export`, which the API starts in the background; the archive goes to `exports/` of the photos bucket for a day |

### Sync

Each side of a sync is compared with its own fingerprint at the last sync, so a field that Google or iCloud writes a little differently does not go back and forth. A card changed on both sides keeps its version here, which goes out again; the other version is in the sync log as a conflict. A field the other side has no place for, or that a device dropped, stays here. A contact deleted on the other side goes to the trash here and can be restored. A hidden card is deleted on the other side as if it were deleted here, and goes there as new when it is shown again. The first sync matches the contacts that are on both sides by UID, then by name and a shared phone or email (a card without a name, by a shared email or phone).

Google needs a web application OAuth client of a Google Cloud project with the People API: its id is `google_client_id`, its secret goes into the SSM SecureString `/<name>/google-client-secret` by hand, and the consent page comes back to `/api/oauth/google`. iCloud needs nothing in AWS: each user enters the Apple ID and an app-specific password (account.apple.com → Sign-In and Security → App-Specific Passwords), kept in SSM per user.

### Sync alerts

In production a sync with Google or iCloud that fails tells its user by mail through SES, from `sender_address` (such as `alert@contacts.example.com`) to the address they sign in with. One mail per run of failures, with the error and a link to the page:

- at once when the sign-in is lost (Google revoked the token, the app-specific password of Apple was revoked): no later sync mends it;
- after `sync_alert_failures` (3) failures in a row for any other error, about 15 minutes, so that a blip of the service passes without a mail.

The state of the sync counts the failures (`failures`, `alerted`); a sync that works, or connecting again, resets them. The mail is in the language the user picked in Settings → Display (the Cognito attribute `locale`), else in English. A mail that SES refuses is logged and tried again at the next failure. A user can turn these mails off in Settings → Notifications.

### Notifications

Settings → Notifications chooses what a user hears about by mail, from the same `sender_address`:

- reminders, each a rule on a line of its own that can be changed, turned off or deleted; a form under the list adds one or changes the one picked:
  - which contacts: all (but the hidden) or only the starred, and with "including hidden" the hidden ones too (marked hidden, or in a hidden group);
  - which groups: any, only the members of some groups, or all but the members of some groups. A hidden group chosen in "only from groups" counts as chosen on purpose; a group deleted since is left out;
  - which dates of the calendar of the page: any, birthdays, anniversaries or other dates, and with "including hidden dates" the ones kept out of the calendars of Google and Apple too (a hidden birthday, a date marked hidden); and when: on the day, a day, three or seven days before, or any number of days up to 365.

  At 9:00 in the user's time zone (Settings → Display: chosen, or automatic, the browser's; kept in the table, `sk = SETTINGS`), one mail a day with every event that a rule makes due, each once; none on a day without events;
- system notifications: the sync alerts above, on unless turned off.

`notifications.tf` makes a function that EventBridge Scheduler (`schedules.tf`) wakes every hour; it reads only the users with a rule that is on (`pk = NOTIFY`), and a user whose hour it is gets the mail. "Send a test mail" mails what the rules make due today, to check that the mails arrive.

The module makes `domain_name` an SES identity (`ses.tf`, unless `ses_identity = false`): Easy DKIM (three CNAMEs), a MAIL FROM domain `mail.<domain_name>` (MX and SPF) and DMARC, in the Route 53 zone. SES verifies the domain a few minutes after the apply. While the SES account of the region is in the sandbox, mails reach only the addresses verified in SES. `demo = true` or an empty `sender_address` turns it off.

## Use the module

The root of this repository is the module, published in the Terraform Registry as [`Tozapid/contacts-serverless/aws`](https://registry.terraform.io/modules/Tozapid/contacts-serverless/aws). It makes no providers: the caller passes `aws` (the region of everything but CloudFront) and `aws.global` (`us-east-1`, CloudFront and its certificate). Every release of [`CHANGELOG.md`](CHANGELOG.md) is a tag `vX.Y.Z` and that version (`X.Y.Z`) of the module in the Registry; a site takes a newer version by a newer `version`, and Settings → Version shows the version of the module and the releases after it.

```hcl
module "contacts" {
  source  = "Tozapid/contacts-serverless/aws"
  version = "0.8.3"

  providers = {
    aws        = aws
    aws.global = aws.global
  }

  name              = "contacts"
  domain_name       = "contacts.example.com"
  dav_domain_name   = "dav.contacts.example.com"
  route53_zone_name = "example.com"
  admin_email       = "you@example.com"
  google_client_id  = "<client id>"
  icloud_enabled    = true
  sender_address    = "alert@contacts.example.com"
}
```

[`examples/production/main.tf`](examples/production/main.tf) is that with its providers and backend. The inputs:

| Variable | Default | What it is |
| --- | --- | --- |
| `name` | — | Prefix of every resource name; bucket names add the account id |
| `admin_email` | — | The first user, an administrator |
| `admin_password` | `""` | Its permanent password; empty: Cognito mails a temporary one |
| `domain_name`, `route53_zone_name` | `""` | The page's name and its public Route 53 zone; empty: the `*.cloudfront.net` address |
| `dav_domain_name` | `""` | The CardDAV server (an API Gateway domain in the same zone); empty: none |
| `google_client_id`, `google_sync_minutes` | `""`, `5` | The sync with Google Contacts; its client secret goes into SSM by hand |
| `icloud_enabled`, `icloud_sync_minutes` | `false`, `5` | The sync with iCloud Contacts |
| `sender_address`, `sync_alert_failures` | `""`, `3` | From address of the mails about a failing sync and of the notifications, on `domain_name`; empty: no mails |
| `ses_identity` | `true` | The module makes `domain_name` the SES identity (`ses.tf`); `false` when the caller manages it |
| `demo` | `false` | Public demo: the sign-in published and filled in, the sync shown and not run, no password change or two-factor authentication, read-only administration, no mails |
| `access_logs_bucket` | `""` | Bucket of the access logs (see [Access logs](#access-logs)) |
| `site_backup` | `false` | Backups of the whole site to `<name>-backups-<account>` (see [Backups](#backups)) |
| `photos_key_from` | preview: its site | Stack whose CloudFront key signs the photo cookies |
| `photo_max_bytes`, `releases_repository` | see `variables.tf` | The size of a photo, the releases Settings → Version compares with |

The zips of the functions are built at plan time in `.build/` of the root module, not of the module: a CI that carries what a plan makes to its apply leaves `.terraform/`, where a module fetched from git lives, behind.

The domains need a public Route 53 zone in the same account, where the module validates the certificates and writes the alias records. With `sender_address`, it makes `domain_name` an SES identity: Easy DKIM, a MAIL FROM domain `mail.<domain_name>` and DMARC, in the same zone. Sign in with the temporary password Cognito mails to `admin_email` and invite the others in Settings → Users.

### The demo

[`demo/`](demo) is the root module of the public demo, and it does **not** deploy the module: only a private bucket and a CloudFront distribution (`demo/site.tf`) at its CloudFront address. It serves `web/` as it is, with two changes: `index.html` loads `demo/web/kit.js` and `demo/web/api.js` in place of the Cognito library, and `config.js` carries the examples. `kit.js`, the same in every `*-serverless` module, stands in for the sign-in, answers `/api` and keeps the changes in the browser; `api.js` holds the rules of this API. **A change of the API that the page relies on goes into `demo/web/api.js` too.** No Lambda, API Gateway, Cognito or DynamoDB.

The demo used to be the module itself. `demo/moved.tf` keeps its bucket and distribution, and so its address; the rest is destroyed. The CI refuses a plan that destroys a data bucket, the table or the user pool, so the first apply after this change is done by hand ([From a workstation](#from-a-workstation)).

The module keeps the input `demo` for anyone who wants a public demo with a server; nothing resets its data.

## Deploy

New to AWS? [`docs/`](docs/README.md) walks through every step with screenshots: the AWS account, Terraform and the AWS CLI, an IAM user for Terraform, Google Contacts and iCloud.

### What you need

1. An S3 bucket for Terraform state (the S3 backend with the native lockfile, Terraform 1.10+).
2. The GitHub OIDC provider in the AWS account and a role for this repository that trusts only jobs of the GitHub environment `demo`. Its permissions: everything named with the `name` prefix (`s3:*` on `arn:aws:s3:::contacts-serverless-*`, the table, functions, roles with `iam:PassRole`, log groups, SSM parameters, EventBridge rules, EventBridge Scheduler schedules and schedule groups), API Gateway, Cognito and CloudFront (their ids are generated), log delivery for API access logs, and the state objects under the state key prefix. The demo needs no ACM, Route 53 or SES; production adds them (SES for the identity of `domain_name` with `sender_address`).
3. In the GitHub repository: the environment `demo`, and the variables `AWS_ROLE_ARN` (the role) and `TF_STATE_BUCKET` (the state bucket). There are no secrets. Optionally `ACCESS_LOGS_BUCKET`: the CI passes it as `access_logs_bucket`, and the CloudFront access logs of the site go there (see [Access logs](#access-logs)); the role then also needs log delivery in `us-east-1` (`logs:PutDeliverySource`, `PutDeliveryDestination`, `CreateDelivery` and their `Get`/`Delete`/`Describe` on names with the prefix) and `s3:GetBucketPolicy` on that bucket.

### GitHub Actions

[`.github/workflows/terraform.yml`](.github/workflows/terraform.yml) only calls the shared workflow of [Tozapid/demo-ci-cd-skeleton](https://github.com/Tozapid/demo-ci-cd-skeleton), with `working_directory: demo`:

- every push and pull request: `terraform fmt` and `terraform validate` of `demo/` and, through `tests/module/`, of the module; the Lambda tests; the page's syntax check;
- pull requests from this repository: `terraform plan` in the environment `demo`;
- a preview of a pull request, by hand: Run workflow with `preview` = its number deploys its last push once more as `contacts-serverless-pr<number>`, with its own state, and comments the address on it. A preview signs photo cookies with the CloudFront key of the main site (read from the SSM parameter `/contacts-serverless/cloudfront-key-ids`), because an account holds at most ten CloudFront public keys; the main site has to be deployed first. The variable `photos_key_from` changes where the key comes from. It is destroyed when the pull request is merged or closed, by hand (`destroy`), or by the daily sweep, which also takes those not deployed for a week;
- a push to `main` or a manual run: plan and apply in the environment `demo`. The job stops if the plan would destroy or replace a bucket, the table or the user pool;
- after `main` is deployed: the tag and the GitHub release of the newest `CHANGELOG.md` entry, once. Every version is a tag the sites pin the module to.

The jobs get AWS credentials from GitHub's OIDC token: no AWS key is stored anywhere.

### Versions and releases

Every entry of [`CHANGELOG.md`](CHANGELOG.md) starts with its version (`## v0.9.0`), with the changes under `### Added`, `### Changed`, `### Fixed` and `### Security`, newest first. A site takes its version from the newest entry of the module it runs, and the release job makes it a tag and a GitHub release. A change that a site has to take over is a new entry, and so a new tag. Settings → Version reads the releases of `releases_repository` and shows those after the version of the site.

### From a workstation

```bash
cd demo
terraform init \
  -backend-config="bucket=<state bucket>" \
  -backend-config="key=terraform-aws-contacts-serverless/terraform.tfstate" \
  -backend-config="region=eu-central-1"
terraform apply
```

## Backups

With `site_backup = true` (production; the demo shows the section with made-up backups) the module backs up the whole site to a bucket of its own, `<name>-backups-<account>` (`site-backup.tf`, encrypted with the AWS managed key `aws/s3`):

- the DynamoDB table, every item as DynamoDB JSON;
- the Cognito users with their attributes, groups and two-factor state, and the groups (Cognito gives no passwords and no authenticator secrets);
- the users' files (the photos and the export archives (`photos/`, `exports/`, as `photos`)) with their content type and metadata;
- the SSM parameters under `/<name>/`, those of the module and those put by hand, with their SecureString values.

Every backup is full: one archive, `backups/<name>-<version>-<id>.tar.gz` (the id is the UTC time it started, such as `20261215T030000Z`), with `table.jsonl`, `users.json`, `ssm.json`, the files under `files/<name>/` and `manifest.json`. It does not depend on any other backup: any one can be deleted or put back alone. Settings → Backups downloads it, and `tar -xzf` opens it. The state of each backup is in `state/<id>.json`; a long one goes up in parts over several invocations of the function. The incremental backups of the earlier versions (`backups/<id>/` and `blobs/`) are deleted after the first full one.

The function `<name>-site-backup` (`lambda/site_backup.py`, the same in every module of this family) runs on the EventBridge Scheduler schedule `<name>-site-backup`, every day at 03:00 UTC at first. Administrators change it in Settings → Backups: on or off, every few hours, every day, every week or every month, the time and the time zone, and how many backups to keep: the newest of each of the last days, weeks and months that have one (3, 3 and 3 at first, about three months back), and with backups every few hours of the last hours too; only periods no shorter than the backups count, so backups every week keep weeks and months, every month months. The function rewrites the schedule, and Terraform leaves its time alone. After each backup it deletes those no rule keeps (one backup often counts as a day, a week and a month at once), and a failed one once a newer backup is done or after 7 days. The section lists the backups with their state and size, takes one at once ("Back up now"), downloads one and deletes one.

Each backup names the version of the module it was made by (the column Version of the section, `version` in `manifest.json`): put it back into that version or a newer one, whose code reads the older records. A backup is put back by hand, from the bucket or from a downloaded archive, with [`scripts/restore_backup.py`](scripts/restore_backup.py) (Python 3 with boto3, the credentials of an administrator of the account). It restores only what it is told to:

```bash
scripts/restore_backup.py --bucket <name>-backups-<account> --list
scripts/restore_backup.py --bucket <name>-backups-<account> --backup latest --dry-run \
  --table <name> --wipe --files photos=<name>-photos-<account> --ssm --pool <user pool id>
scripts/restore_backup.py --archive <name>-<version>-<id>.tar.gz --dry-run --table <name>
```

`--table` writes the items over those of the same key (`--wipe` first deletes those the backup does not have), `--files` copies back the files whose content differs, with their content type, `--ssm` overwrites the parameters, `--pool` makes the users and groups that are missing (Cognito mails them a temporary password; `--suppress-invitations` does not) and leaves existing users alone. A restored user signs in with a new password and pairs the authenticator again.

The bucket costs what it stores: the table and the users are kilobytes to megabytes, and every backup holds the files again, so they count once for each backup kept. A daily backup is a few seconds of Lambda.

## Access logs

Off by default. With `access_logs_bucket` set (the repository variable `ACCESS_LOGS_BUCKET` in CI), `access-logs.tf` turns on the standard logs (v2) of CloudFront: CloudWatch delivers a gzipped JSON line per request from `us-east-1` to `cloudfront/<name>/<yyyy>/<MM>/<dd>/` of that bucket, at no charge for the delivery to S3. A line holds the date and time, the address and country of the viewer, the method, path, status, bytes, time taken, referrer, user agent, cache result and host. The photos bucket also writes S3 server access logs there, under `s3/` partitioned by the date of the request.

The bucket is yours, in the same account: its policy has to let `delivery.logs.amazonaws.com` put objects under `cloudfront/` (and read the bucket ACL) and `logging.s3.amazonaws.com` under `s3/`, conditioned on the account. [terraform-aws-account-serverless](https://github.com/Tozapid/terraform-aws-account-serverless) reads such a bucket and shows the traffic of each site.

## Access and security

- `/api/*` takes only a Cognito token (JWT authorizer); the Lambda also wants a verified email in it, and users cannot change their email. Each user sees and changes only their own address book.
- Photos are private; the API sets a CloudFront signed cookie for one hour that opens only the photos of that user, and photos are served with `Content-Security-Policy: sandbox`.
- CardDAV clients sign in with an app password of their own, kept as a salted hash; Google refresh tokens and iCloud app-specific passwords are SSM SecureStrings, never in the table.
- The page builds its DOM itself and its content security policy allows scripts only from itself and two pinned jsDelivr packages with subresource integrity.

## Tests

```bash
cd lambda && python3 -m unittest discover -v -p '*_test.py'
```

The tests use no network: DynamoDB, S3, Cognito, SSM, SES and the People API are faked, and iCloud is the CardDAV server of this very app with a second user, so the client of iCloud talks to a real server. The examples of the static demo go through the API too.

## Cost

| Service | Test environment (demo) | Production, light use* |
| --- | --- | --- |
| Lambda, EventBridge, API Gateway, Cognito, CloudFront | — | free allowances |
| DynamoDB on demand, S3, CloudWatch Logs | — | a few cents |
| **Total** | **under $0.01 a month** | **under $1 a month** |

\* A handful of users and devices, syncs every 5 minutes. A WAF web ACL is left out on purpose: it alone would cost about $5–6 a month. Prices change; check the AWS pricing pages for your region.

## Repository

| Path | What it is |
| --- | --- |
| `lambda.tf`, `iam.tf`, `lambda/contacts.py`, `lambda/vcard.py` | The API, its permissions, the cards and vCard |
| `carddav.tf`, `lambda/carddav.py` | The CardDAV server |
| `google.tf`, `lambda/google_sync.py` | The sync with Google Contacts (with `google_client_id`) |
| `icloud.tf`, `lambda/icloud_sync.py` | The sync with iCloud Contacts (with `icloud_enabled`) |
| `ses.tf` | The SES identity of `domain_name` for the sync alerts and the notifications (production with `sender_address`) |
| `notifications.tf`, `lambda/notifications.py` | Settings → Notifications and the hourly function that mails the reminders (production with `sender_address`) |
| `apigateway.tf`, `cognito.tf` | The API and the users |
| `dynamodb.tf`, `s3.tf` | The table, the page and photo buckets |
| `cloudfront.tf`, `cloudfront/`, `dns.tf`, `frontend.tf`, `web/` | The distribution, the domains, the page, its fields (`fields.js`) and translations (`i18n.js`) |
| `seed/seed.json` | The examples of the static demo |
| `main.tf`, `terraform.tf`, `variables.tf`, `outputs.tf` | The module: its providers (`aws`, `aws.global`), inputs and outputs |
| `demo/` | The public demo: static files, with `demo/web/` in place of the API |
| `tests/module/` | A call of the module for `terraform validate` in the CI |
| `examples/production/` | A starting point for production |
| `docs/` | Setup guides with screenshots: AWS account, Terraform, IAM user, Google, iCloud |

## Limitations

- Apple has no API for contacts but the CardDAV server of iCloud, which is not documented for third parties; it takes an app-specific password that also opens the mail and the calendars of the Apple ID.
- Google's People API asks for a consent screen; until Google verifies the app, users see a warning and there may be at most 100 of them.
- The new Outlook and Outlook for Mac speak no CardDAV: they import and export vCard only.

## License

[MIT](LICENSE)
