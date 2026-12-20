# Changelog

## v0.13.0

### Changed

- The public demo is static files on S3 and CloudFront (`demo/`): the page of `web/`, with the answers of the API made in the visitor's browser (`demo/web/`). It no longer deploys the module.

### Removed

- The reset of the demo: the function `<name>-reset`, its schedule, roles, log group and SSM parameter, and the input `reset_delay_hours`. A site that sets `reset_delay_hours` takes the line out; one that does not has nothing to do.

## v0.12.0

### Changed

- Every backup is full: one archive, `backups/<name>-<version>-<date>.tar.gz`, that holds the table, the users, the parameters and every file of the users (with its content type and metadata) and `manifest.json`, whatever the other backups hold. Before, a backup listed the files and stored only those no earlier backup had (`blobs/`), so its size showed only what was new and it looked worthless once the first was deleted. The archive goes up in parts (S3 multipart upload), over several invocations of the function for a big site; its state is in `state/<id>.json`. The column of the size in Settings → Backups is now the size of the archive.
- `scripts/restore_backup.py` reads the archive, from the bucket (`--backup`) or a downloaded copy (`--archive`).
- The function gets `SITE_NAME` for the name of the archive, and `s3:AbortMultipartUpload` on the backup bucket in place of the tagging permissions it no longer needs.
- The first backup after the upgrade deletes the incremental backups of the earlier versions; nothing to do by hand. The bucket then holds one archive for each backup kept, the files included.
- Settings → Backups lists the backups in two lines each, when and how, then what it holds and its size, with the buttons on the right (under it on a narrow screen), in place of a table too wide for the dialog.
- Backups are kept grandfather-father-son: after each backup stays the newest of each of the last 3 days, 3 weeks and 3 months that have one (and, with backups every few hours, of the last 3 hours), the rest is deleted; only periods no shorter than the backups count (every week: weeks and months; every month: months). Settings → Backups sets the numbers, 0 to 100 each, and offers only those periods, and shows in the list what each backup is kept as. The settings Keep, days and Keep at least are gone (`retention_days` and `keep_min` in `settings.json` are ignored). A failed backup goes once a newer one is done, or after 7 days.

### Added

- Settings → Backups downloads a backup: a link to its archive in S3, valid for an hour.

## v0.11.0

### Added

- A loading indicator (`web/loading.js`, `web/loading.css`, the same in every `*-serverless` module). A site nobody has opened for a while answers slowly, a cold start of the Lambda functions and Cognito, and the page looked stuck for those seconds: now a spinner holds the page until it starts, a bar runs along the top while a request to the API or to Cognito takes longer than 0.3 s, and after 2.5 s a note says the server is waking up (in the language of the page). A quick request shows nothing; with reduced motion the bar pulses instead of running.

## v0.10.0

### Added

- `site_backup`: backups of the whole site to a bucket of the module, `<name>-backups-<account>` (`site-backup.tf`, `lambda/site_backup.py`): the table, the Cognito users and groups, the files and the SSM parameters under `/<name>/`. Administrators set how often, when and how long to keep them in Settings → Backups, take one at once and delete one; each backup names the version of the module that made it; `scripts/restore_backup.py` puts a backup back (README, Backups). Off by default; the demo shows the section turned off.

### Changed

- The full export is named export instead of backup, so that backup means the backups of the site: `export.tf` (blocks `moved` keep the state), `lambda/export.py`, the function `<name>-export` and its log group, which the next apply makes anew in place of `<name>-backup`; `EXPORT_FUNCTION` instead of `BACKUP_FUNCTION`, the archive `contacts-export-<time>.zip`. The API (`/api/backup`) and the state (`sk = BACKUP`) stay.

## v0.9.2

### Changed

- The syncs with Google and iCloud and the hourly notifications run on schedules of EventBridge Scheduler (`schedules.tf`: the group `<name>`, the role `<name>-scheduler`) instead of scheduled EventBridge rules, which AWS now calls legacy. The next apply deletes the rules `<name>-google`, `<name>-icloud` and `<name>-notifications` and makes schedules of the same names; their times do not change. A deploy role needs `scheduler:*Schedule*` on `schedule/<name>*` and `schedule-group/<name>*` (see README).

## v0.9.1

### Security

- The signed cookies of CloudFront are signed with SHA-256 instead of SHA-1 (RSASSA-PKCS1-v1_5, the same key), with the cookie `CloudFront-Hash-Algorithm=SHA256`.
- The certificate of `domain_name` is ECDSA P-256 (`EC_prime256v1`) instead of RSA 2048: the next apply makes a new one and moves CloudFront to it.
- The security policy of a custom domain is `TLSv1.2_2025` instead of `TLSv1.2_2021`: it drops the SHA-224 signature schemes and the CHACHA20 ciphers, and keeps TLS 1.3 with its post-quantum key exchange.

## v0.9.0

### Added

- Settings → Notifications: reminders by mail of the events of the calendar, each a rule on a line of its own that can be changed, turned off or deleted, put together in a form: which contacts (all or only the starred, optionally the hidden ones too), which groups (any, only some, or all but some), which dates (any, birthdays, anniversaries or other dates, optionally the ones kept out of the calendars too), when (on the day, a day, three or seven days before, or any number of days). At 9:00 in the user's time zone, one mail a day with every event due. A function that EventBridge wakes every hour (`notifications.tf`, `lambda/notifications.py`) sends them through SES from `sender_address`; the demo sends nothing.
- System notifications in the same tab: the mails about a failing sync with Google or iCloud can be turned off. "Send a test mail" checks that the mails arrive.
- Settings → Display holds the language (the Language tab is gone) and the time zone of the account, chosen or automatic (the browser's), kept in the table (`sk = SETTINGS`, `/api/settings`): the page shows times in it and the reminders come at 9:00 there.
- The password and two-factor authentication share one tab, Settings → Password and 2FA.
- The settings window is wider.

## v0.8.3

### Added

- Guides in `docs/`, with screenshots: creating an AWS account, installing Terraform and the AWS CLI, an IAM user for Terraform, and connecting Google and iCloud Contacts. The README links them under Deploy.

### Changed

- The module is in the Terraform Registry as `Tozapid/contacts-serverless/aws`, and the repository is renamed to `terraform-aws-contacts-serverless`, the name the Registry takes. A site takes the module as `source = "Tozapid/contacts-serverless/aws"` with `version = "X.Y.Z"` instead of `git::…?ref=vX.Y.Z`; the old address of the repository still redirects, so a site on a git source keeps working.
- `releases_repository` defaults to `Tozapid/terraform-aws-contacts-serverless`, and the link to the source on the sign-in page goes there.

### Fixed

- The release of a version is the tag `v0.8.3`, as the entry of this changelog writes it; the latest releases before it went out as tags without the `v`, such as `0.8.2`, and stay so. Settings → Version lists the releases of both kinds.

## v0.8.2

### Changed

- The functions run on Python 3.15 with lazy imports (PEP 810, `PYTHON_LAZY_IMPORTS=all`): a module loads when it is first used, so a cold start skips what the request does not need, about a fifth less time to the first answer of the API.
- The page asks Cognito for the language and the API for the account at the same time when it opens, instead of one after the other.

## v0.8.1

### Fixed

- The family graph no longer draws lines across people and names: the line from a single parent to a child starts under the parent's name, a person with several spouses stands in the middle with the spouses either side, and a couple with somebody between them is joined by a double arc over the row instead of a line through the people between.

## v0.8.0

### Added

- Keyboard shortcuts: ⌘↩ (Ctrl+Enter on Windows and Linux) saves the card being edited, also while typing in a field; ⌘K opens a search window over the page (the arrows choose a card, ↩ opens it, and with nothing typed it offers the cards changed last); / goes to the search of the list, N makes a new contact, E edits the open card, H opens its history, C the calendar; Esc leaves the editor as "Cancel" does and closes a card back to the list; and ? lists them all (also in the ⋯ menu). The single keys work when nothing is being typed and no window is open.

### Changed

- The family graph is a family tree: a row per generation, the older above, couples side by side, and the people further out as far as four steps of kinship (friends and colleagues of the open card only). The relation tells the generation, in its key or in the words of the card in any of the four languages ("мама", "прабабушка", "двоюродный дядя", "grandson"). Parents and children are joined from above, a couple with a double line, brothers and sisters without their parents by a bracket, the other kin by a dashed line and the rest by a dotted arc over the row; two people are joined once, whoever's card names whom, and under each name is who the person is to the open card. A person can be dragged and the lines follow; the wheel, a pinch or the buttons zoom ("Fit" shows the whole family, as on opening), and dragging the background pans. Photos are in the circles and the legend shows the lines drawn.

## v0.7.0

### Added

- A calendar beside Settings, in a window over the page: every birthday and date of the cards on a month grid (a list on a phone), with the age or the years since. The ones the calendars of Google and Apple show and the ones they do not are told apart, with why (the date is kept out of the calendars, or the card is hidden, itself or with its group). 29 February falls on the 28th in other years. The kinds of events above the grid are the filter: a click shows only that kind, a second click all of them again. The window keeps its size from month to month: six weeks of cells of one height, and the events of a busy day scroll inside their cell.

## v0.6.0

### Added

- Any date of a card, not only the birthday, can be kept out of the calendars: a switch by the date sends it to the devices and iCloud as a plain date labelled "Anniversary (not in calendar) - managed by …" (or the label of the date), and to Google as a custom field instead of an event, since the birthdays calendar of Google shows the events of a contact too. It comes back from all of them as the same date with the switch on (`dates[].hidden`), and a device that drops it does not erase it.
- Hidden cards (`hidden`): a card marked hidden stays in the address book with its history, and the sync deletes it from Google, iCloud and the CardDAV devices (the sync log says "hidden here"); with the mark off, it goes to them again as a new card. The editor has the switch, the card and the list mark such cards and has a filter "Hidden". A vCard import keeps the mark.
- Hidden groups: on the page of a group, "Hide the group" keeps the group and every card in it here only, and the sync deletes them from Google, iCloud and the CardDAV devices; a card added to the group is hidden too, a card taken out of it comes back. "Show on the devices" sends them back. The CardDAV server reports the cards a group hid or gave back as gone or changed since then (`dav_at`), though the cards themselves did not change.
- The trash in Settings → Trash: the deleted cards with their fields as they were deleted, searched across every field with the rules of the list, restored with one click or deleted for good. The trash entry of a card (`DELETED#`) now keeps the card and the version to restore; an entry of an earlier version gets them from the newest version of its card the first time the trash is listed.
- The list sorts by the last change too, newest first, with the time of the change on each row.
- A print style: an open card prints alone, with its photo and every field it has, without the buttons, the list and the bar on top; with no card open the list prints. The print is light in the dark scheme too.
- Settings → Export: every card as one vCard file, or a full export, a ZIP archive of the whole address book: `contacts.vcf`, `contacts.json` (every field), `history.json` (every version of every card), `trash.json`, `groups.json`, `drafts.json`, `sync-log.json`, `devices.json` (names only) and `photos/`. A function of its own, `<name>-backup` (`lambda/backup.py`, `backup.tf`, 15 minutes, 4 GB of `/tmp`), builds it in the background, since a book with many photos takes longer than API Gateway waits: `POST /api/backup` starts it, `GET /api/backup` tells how it goes and gives a link for a day. The API may now start that function and abort a multipart upload under `exports/`.

### Changed

- The editor shows the fields an address book usually has: name, company and title, phones, emails, addresses, birthday and notes. Websites, dates, related people, messengers, social profiles and custom fields show once they have a value or are added with "Add field". The editor learns from the book: a field of "Add field" that is filled in at least a fifth of the 100 cards changed last (and in three at least), such as "File as", is there at once.
- "Deleted" in the menu of the list became the trash in Settings; `#/deleted` opens it.
- A card is deleted from its editor: the card shows only what it holds and the ways to look at it (history, family graph, vCard), and "Delete" is beside "Cancel" and "Save".

## v0.5.0

### Changed

- The demo is reset six hours after the first change instead of every hour, and not at all while nobody changes anything: most hours of a demo cost nothing now. The first change through the API (any request but a read that succeeds) makes a one-off schedule `<name>-reset` of EventBridge Scheduler, which calls the reset function `reset_delay_hours` later with the role `<name>-reset-scheduler` and then deletes itself; while it waits, further changes make none. The EventBridge rule of the hourly reset is gone. `reset_schedule` became `reset_delay_hours`, a number of hours (`0`, the default, no reset; `6` in the demo).
- The sign-in page of the demo says when it goes back to the start: six hours after a change.

## v0.4.1

### Removed

- `demo/moved.tf`: the state of the demo already keeps its resources under `module.contacts`. A site that still has the resources at the top of its state moves them in its own root module before taking this version.

## v0.4.0

### Changed

- The repository is a Terraform module: the root makes no providers and no backend (the caller passes `aws` and `aws.global`), and a site is a module call pinned to a release tag, `git::https://github.com/Tozapid/contacts-serverless-aws.git?ref=vX.Y.Z`; a newer version of a site is a newer `ref`. The public demo is a call of the module in `demo/`, which the CI deploys (`working_directory: demo`); `demo/moved.tf` moves its resources under `module.contacts` in the state. The defaults are those of a production site (`demo = false`, no reset); `name` and `admin_email` have none. New input `ses_identity` (false when the caller manages the SES identity of the domain). The region comes from the provider, the tags from its `default_tags`; the zips of the functions are built in `.build/` of the root module. `examples/production.tfvars` became `examples/production/main.tf`.
- On an iPhone the page no longer zooms in on a tap into a field: fields on touch screens are 16px (Safari zooms into smaller text), and the text size does not change on rotation. A dialog is as high as the visible screen (`100dvh`), not as the screen behind the bars of the browser.

### Fixed

- A preview could not be deployed once the account held ten CloudFront public keys (`TooManyPublicKeys`), a limit that is not raised. A preview (`<name>-pr<N>`) now signs photo cookies with the key of the main site, which publishes its ids in the SSM parameter `/<name>/cloudfront-key-ids`; only the main site makes a key. `photos_key_from` names another stack to borrow from, or `""` for a key of its own. The main site has to be deployed with this version before the first such preview.

## v0.3.0

### Added

- CloudFront access logs, optional: with `access_logs_bucket` set, the standard logs (v2) of the distribution go to that bucket under `cloudfront/<name>/` as JSON lines, and the S3 server access logs of the photos bucket under `s3/`, for an overview of the account such as [account-serverless-aws](https://github.com/Tozapid/account-serverless-aws) to read. The CI passes the repository variable `ACCESS_LOGS_BUCKET`; unset, there are none.

## v0.2.0

### Added

- A mail through SES to a user whose sync with Google or iCloud fails: at once when the sign-in is lost, after three failures in a row otherwise; one mail per run of failures, in the language picked on the page, else in English. The stack makes `domain_name` an SES identity with DKIM, MAIL FROM and DMARC for it (`sender_address`, production only; the demo sends nothing).

## v0.1.0

### Added

- Address books of their own per user, with every field of Apple Contacts and Google Contacts: name with pronunciation, maiden name, nickname, "file as", pronouns, work, phones, emails, addresses, websites, a birthday with or without a year, dates, related people, messengers, social profiles, custom fields, favourites, notes and a photo, taken from a file or pasted from the clipboard (a button, or ⌘V / Ctrl+V in the editor) and opened full size on a click.
- The history of every card with the differences between versions and a restore of any version; deleted cards to restore or purge.
- Instant search across every field, phone numbers by their digits, and in the other keyboard layout (`Jkmuf` finds "Ольга"); a switch searches the history of changes and the deleted cards too.
- Drafts: an edit not saved yet is kept on the server and comes back after a reload or on another device.
- Duplicates by a shared phone, a shared email or the same name, merged with a choice of the card to keep; a merge can be undone.
- Groups as Apple keeps them: create, rename, delete, a page per group with its members; the smart group "No group" lists the cards in no group.
- Family relations between cards in their own words, the cards that list a card, and a family graph two steps out.
- A birthday kept out of the calendars of Google and Apple: it goes out as a plain labelled date and stays on the card.
- Import and export of vCard 2.1, 3.0 and 4.0 with the labels of Apple and the photos.
- Sync over CardDAV with Apple Contacts, Thunderbird, Android (DAVx⁵) and Outlook, with app passwords and a profile for Apple devices; sync both ways with Google Contacts (People API) and with iCloud Contacts (CardDAV with an app-specific password). The address book is the source of truth, and the sync log tells what changed where.
- Settings: password, two-factor authentication, language (English, Russian, French, Italian), name order, hiding the cards without a phone, sync, users for administrators, version.
- The public demo: the sign-in published and filled in, the sync with Google, iCloud and devices shown but not run, the administration read-only, and an hourly reset to the examples of `seed/seed.json`.
