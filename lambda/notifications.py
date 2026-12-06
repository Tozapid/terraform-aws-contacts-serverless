"""Notifications by mail: what each user wants to hear about, and the function
that tells them.

Settings → Notifications keeps a user's choice in sk = NOTIFY of their
partition:

  birthdays, anniversaries, dates  the events of the calendar of the page to
                   remind of: the birthdays, the dates labelled "anniversary"
                   and every other date of the cards;
  days             how many days before an event to remind of it, a list of
                   0 (the day itself), 1, 3 and 7;
  starred_only     only the events of the starred cards;
  hour, timezone   when the reminder comes: the hour of the day in the time
                   zone of the user's browser;
  sync_errors      the mail about a sync with Google or iCloud that fails
                   (contacts.send_sync_alert); on unless turned off;
  releases         administrators only: a mail about a new release of the
                   site (RELEASES_REPOSITORY);
  sent, release_sent  the local day of the last reminder and the release last
                   told about, so that nothing is mailed twice.

A user who wants anything on a schedule is also listed under pk = NOTIFY,
sk = <email>, so that the function that EventBridge wakes every hour reads
that list instead of the whole table. A user whose hour it is gets one mail
with every event of the days asked for, none on a day without events. The
calendar of the page is the reference: an event kept out of the calendars of
Google and Apple, or of a hidden card, is reminded of too, and 29 February
falls on the 28th in other years. Mails go through SES from SENDER, in the
language the user picked on the page; without SENDER (the demo) nothing is
sent.
"""

import logging
import os
import re
from datetime import datetime, timedelta, timezone

import contacts
import vcard

logger = logging.getLogger()
logger.setLevel(logging.INFO)

DAYS = (0, 1, 3, 7)
EVENT_KINDS = ("birthdays", "anniversaries", "dates")
DEFAULTS = {
    "birthdays": False,
    "anniversaries": False,
    "dates": False,
    "days": [0],
    "starred_only": False,
    "hour": 9,
    "timezone": "UTC",
    "sync_errors": True,
    "releases": False,
}
TIMEZONE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$")
TEST_SECONDS = 60

TEXT = {
    "en": {
        "subject.one": "Reminder: {first}",
        "subject.many": "Reminder: {first} and {count} more",
        "intro": "Coming up in your address book:",
        "when.0": "Today",
        "when.1": "Tomorrow",
        "when.n": "In {days} days, {date}",
        "birthday": "birthday",
        "anniversary": "anniversary",
        "other": "date",
        "turns": "turns {years}",
        "years": "{years} years",
        "settings": "Settings → Notifications: {site}",
        "test.subject": "Test of the notifications",
        "test.none": "This is a test: the mails of the address book reach you. Nothing is coming up in the next {days} days.",
        "test.intro": "This is a test: the mails of the address book reach you.",
        "release.subject": "A new version of the address book: {version}",
        "release.text": "Version {version} is out; this site runs {current}.",
        "release.link": "Release notes: {url}",
        "release.settings": "Settings → Version: {site}",
    },
    "ru": {
        "subject.one": "Напоминание: {first}",
        "subject.many": "Напоминание: {first} и ещё {count}",
        "intro": "Скоро в вашей адресной книге:",
        "when.0": "Сегодня",
        "when.1": "Завтра",
        "when.n": "Через {days} дн., {date}",
        "birthday": "день рождения",
        "anniversary": "годовщина",
        "other": "дата",
        "turns": "исполнится {years}",
        "years": "{years} лет",
        "settings": "Настройки → Оповещения: {site}",
        "test.subject": "Проверка оповещений",
        "test.none": "Это проверка: письма адресной книги до вас доходят. В ближайшие {days} дн. событий нет.",
        "test.intro": "Это проверка: письма адресной книги до вас доходят.",
        "release.subject": "Новая версия адресной книги: {version}",
        "release.text": "Вышла версия {version}; на этом сайте {current}.",
        "release.link": "Что нового: {url}",
        "release.settings": "Настройки → Версия: {site}",
    },
    "fr": {
        "subject.one": "Rappel : {first}",
        "subject.many": "Rappel : {first} et {count} de plus",
        "intro": "Bientôt dans votre carnet d’adresses :",
        "when.0": "Aujourd’hui",
        "when.1": "Demain",
        "when.n": "Dans {days} jours, {date}",
        "birthday": "anniversaire",
        "anniversary": "anniversaire de mariage",
        "other": "date",
        "turns": "aura {years} ans",
        "years": "{years} ans",
        "settings": "Réglages → Notifications : {site}",
        "test.subject": "Test des notifications",
        "test.none": "Ceci est un test : les mails du carnet d’adresses vous parviennent. Rien de prévu dans les {days} prochains jours.",
        "test.intro": "Ceci est un test : les mails du carnet d’adresses vous parviennent.",
        "release.subject": "Une nouvelle version du carnet d’adresses : {version}",
        "release.text": "La version {version} est sortie ; ce site est en {current}.",
        "release.link": "Notes de version : {url}",
        "release.settings": "Réglages → Version : {site}",
    },
    "it": {
        "subject.one": "Promemoria: {first}",
        "subject.many": "Promemoria: {first} e altri {count}",
        "intro": "In arrivo nella tua rubrica:",
        "when.0": "Oggi",
        "when.1": "Domani",
        "when.n": "Tra {days} giorni, {date}",
        "birthday": "compleanno",
        "anniversary": "anniversario",
        "other": "data",
        "turns": "compie {years} anni",
        "years": "{years} anni",
        "settings": "Impostazioni → Notifiche: {site}",
        "test.subject": "Prova delle notifiche",
        "test.none": "Questa è una prova: le mail della rubrica ti arrivano. Nessun evento nei prossimi {days} giorni.",
        "test.intro": "Questa è una prova: le mail della rubrica ti arrivano.",
        "release.subject": "Una nuova versione della rubrica: {version}",
        "release.text": "È uscita la versione {version}; questo sito usa la {current}.",
        "release.link": "Note di rilascio: {url}",
        "release.settings": "Impostazioni → Versione: {site}",
    },
}


# The settings -----------------------------------------------------------------------

def prefs_item(owner):
    return contacts.table().get_item(Key={"pk": contacts.user_pk(owner), "sk": "NOTIFY"}, ConsistentRead=True).get("Item") or {}


def prefs(owner, item=None):
    """The user's choice, with the defaults for what they never chose."""
    item = prefs_item(owner) if item is None else item
    found = {key: contacts.plain(item[key]) if key in item else (list(value) if isinstance(value, list) else value) for key, value in DEFAULTS.items()}
    found["days"] = sorted({day for day in found["days"] if day in DAYS}) or [0]
    return found


def scheduled(found):
    return any(found[kind] for kind in EVENT_KINDS) or found["releases"]


def public_state(owner, admin):
    found = prefs(owner)
    if not admin:
        found.pop("releases")
    return {**found, "mail": mail_on(), "admin": admin}


def mail_on():
    return bool(os.environ.get("SENDER")) and not contacts.demo()


def save(owner, payload, admin):
    if not isinstance(payload, dict):
        raise contacts.ApiError(400, "bad_json_object")
    item = prefs_item(owner)
    found = prefs(owner, item)
    for key in ("birthdays", "anniversaries", "dates", "starred_only", "sync_errors", "releases"):
        if key not in payload:
            continue
        if not isinstance(payload[key], bool):
            raise contacts.ApiError(400, "bad_notifications", key)
        if key == "releases" and not admin:
            continue
        found[key] = payload[key]
    if "days" in payload:
        days = payload["days"]
        if not isinstance(days, list) or not days or any(isinstance(day, bool) or day not in DAYS for day in days):
            raise contacts.ApiError(400, "bad_notifications", "days")
        found["days"] = sorted(set(days))
    if "hour" in payload:
        hour = payload["hour"]
        if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
            raise contacts.ApiError(400, "bad_notifications", "hour")
        found["hour"] = hour
    if "timezone" in payload:
        zone = payload["timezone"]
        if not isinstance(zone, str) or len(zone) > 64 or not TIMEZONE_RE.fullmatch(zone):
            raise contacts.ApiError(400, "bad_notifications", "timezone")
        found["timezone"] = zone
    # A new hour or zone may make today's reminder due again; "sent" keeps it
    # from coming twice.
    record = {**found, "pk": contacts.user_pk(owner), "sk": "NOTIFY", "at": contacts.now_iso()}
    for key in ("sent", "release_sent"):
        if key in item:
            record[key] = item[key]
    contacts.table().put_item(Item=record)
    if scheduled(found):
        contacts.table().put_item(Item={"pk": "NOTIFY", "sk": owner, "at": contacts.now_iso()})
    else:
        contacts.table().delete_item(Key={"pk": "NOTIFY", "sk": owner})
    return public_state(owner, admin)


def sync_errors_on(owner):
    """Whether the user wants the mails about a failing sync; yes when the
    choice cannot be read."""
    try:
        return prefs(owner)["sync_errors"]
    except Exception:
        logger.warning("notification settings of %s not read", owner, exc_info=True)
        return True


# The events -------------------------------------------------------------------------

def kind_of(label):
    return "anniversaries" if label == "anniversary" else "dates"


def card_events(item):
    """(kind, label, month, day, year or None) of every birthday and date of a card."""
    found = []

    def add(value, kind, label):
        match = contacts.DATE_RE.fullmatch(value or "")
        if match:
            found.append((kind, label, int(match.group(2)), int(match.group(3)), None if match.group(1) == "-" else int(match.group(1))))

    for key in ("birthday", "hidden_birthday"):
        add(item.get(key), "birthdays", "birthday")
    for entry in item.get("dates") or []:
        label = entry.get("label") or "other"
        add(entry.get("value"), kind_of(label), label)
    return found


def falls_on(month, day, when):
    if (month, day) == (when.month, when.day):
        return True
    # 29 February on the 28th when the year has none.
    leap = when.year % 4 == 0 and (when.year % 100 != 0 or when.year % 400 == 0)
    return (month, day) == (2, 29) and (when.month, when.day) == (2, 28) and not leap


def upcoming(owner, found, today):
    """Every event the user asked for in the days asked for after today:
    a list of (days, date, name, kind, label, year) by day and name."""
    kinds = {kind for kind in EVENT_KINDS if found[kind]}
    if not kinds:
        return []
    events = []
    fields = ["id", "prefix", "first", "middle", "last", "suffix", "company", "nickname", "emails", "phones",
              "birthday", "hidden_birthday", "dates", "starred"]
    for item in contacts.all_current(owner, fields):
        if found["starred_only"] and not item.get("starred"):
            continue
        name = vcard.display_name(item) or contacts.first_value(item) or "—"
        for kind, label, month, day, year in card_events(item):
            if kind not in kinds:
                continue
            for days in found["days"]:
                when = today + timedelta(days=days)
                if falls_on(month, day, when):
                    events.append((days, when, name, kind, label, year))
    events.sort(key=lambda event: (event[0], event[2].casefold(), event[4]))
    return events


def event_line(words, event):
    days, when, name, kind, label, year = event
    if kind == "birthdays":
        what = words["birthday"]
    elif label in ("anniversary", "other"):
        what = words[label]
    else:
        what = label
    line = f"• {name} — {what}"
    if year and when.year > year:
        line += ", " + words["turns" if kind == "birthdays" else "years"].format(years=when.year - year)
    return line


def digest(words, events):
    lines = []
    for days in sorted({event[0] for event in events}):
        day = [event for event in events if event[0] == days]
        when = day[0][1]
        head = words["when.0"] if days == 0 else words["when.1"] if days == 1 else words["when.n"].format(days=days, date=when.isoformat())
        lines.append(head + ":\n" + "\n".join(event_line(words, event) for event in day))
    return "\n\n".join(lines)


def send(owner, subject, text):
    sender = os.environ.get("SENDER", "")
    if not sender or contacts.demo():
        return False
    words = contacts.ALERT_TEXT[contacts.user_language(owner)]
    try:
        contacts.ses().send_email(
            FromEmailAddress=f"{words['sender']} <{sender}>",
            Destination={"ToAddresses": [owner]},
            Content={"Simple": {
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {"Text": {"Data": text + "\n", "Charset": "UTF-8"}},
            }},
        )
    except Exception:
        # In the SES sandbox an address that is not verified is refused.
        logger.exception("notification to %s not sent", owner)
        return False
    return True


def site():
    return os.environ.get("SITE_URL", "").rstrip("/")


def reminder(owner, found, today):
    """Mails the events due; whether a mail went."""
    events = upcoming(owner, found, today)
    if not events:
        return False
    words = TEXT[contacts.user_language(owner)]
    first = events[0][2]
    subject = words["subject.one"].format(first=first) if len(events) == 1 else words["subject.many"].format(first=first, count=len(events) - 1)
    return send(owner, subject, "\n\n".join([words["intro"], digest(words, events), words["settings"].format(site=site())]))


def test(owner):
    """Settings → Notifications → Send a test: the reminder of now, whatever
    the hour, or a word that the mails arrive."""
    if not mail_on():
        raise contacts.ApiError(409, "notifications_off")
    item = prefs_item(owner)
    last = contacts.as_int(item.get("test_at"))
    now = int(datetime.now(timezone.utc).timestamp())
    if now - last < TEST_SECONDS:
        raise contacts.ApiError(429, "notifications_wait")
    found = prefs(owner, item)
    today = local_now(found["timezone"]).date()
    words = TEXT[contacts.user_language(owner)]
    # Nothing chosen yet: the test shows what every kind of event would.
    if not any(found[kind] for kind in EVENT_KINDS):
        found = {**found, **{kind: True for kind in EVENT_KINDS}}
    events = upcoming(owner, found, today)
    if events:
        text = "\n\n".join([words["test.intro"], digest(words, events), words["settings"].format(site=site())])
    else:
        text = "\n\n".join([words["test.none"].format(days=max(found["days"]) + 1), words["settings"].format(site=site())])
    if item:
        contacts.table().put_item(Item={**item, "test_at": now})
    else:
        contacts.table().put_item(Item={"pk": contacts.user_pk(owner), "sk": "NOTIFY", "test_at": now})
    if not send(owner, words["test.subject"], text):
        raise contacts.ApiError(502, "notifications_failed")
    return {"sent": True}


# The schedule -----------------------------------------------------------------------

def local_now(zone, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return now.astimezone(ZoneInfo(zone))
    except Exception:
        logger.warning("time zone %s not known, UTC instead", zone)
        return now


def admins():
    pool = contacts.env("USER_POOL_ID")
    found = set()
    for page in contacts.cognito().get_paginator("list_users_in_group").paginate(UserPoolId=pool, GroupName=contacts.admin_group()):
        found.update(contacts.user_email(user) for user in page.get("Users", []))
    return found


def release_mail(owner, info):
    words = TEXT[contacts.user_language(owner)]
    latest = info["newer"][0]
    text = "\n\n".join([
        words["release.text"].format(version=latest["version"], current=info["version"]),
        words["release.link"].format(url=latest.get("url") or info["url"]),
        words["release.settings"].format(site=site()),
    ])
    return send(owner, words["release.subject"].format(version=latest["version"]), text)


def notify_user(owner, now, context):
    """Whatever is due for one user at this hour; what was sent."""
    item = prefs_item(owner)
    if not item:
        contacts.table().delete_item(Key={"pk": "NOTIFY", "sk": owner})
        return []
    found = prefs(owner, item)
    local = local_now(found["timezone"], now)
    if local.hour != found["hour"]:
        return []
    today = local.date().isoformat()
    sent, changes = [], {}
    if item.get("sent") != today:
        if reminder(owner, found, local.date()):
            sent.append("reminder")
        # A day without events is done too.
        changes["sent"] = today
    if found["releases"] and owner in context.admins():
        info = context.releases()
        if info.get("newer") and info["newer"][0]["version"] != item.get("release_sent"):
            if release_mail(owner, info):
                sent.append("release")
                changes["release_sent"] = info["newer"][0]["version"]
    if changes:
        contacts.table().put_item(Item={**prefs_item(owner), **changes})
    return sent


class Run:
    """What the users of one run share, read once and only when needed."""

    def __init__(self):
        self._admins = None
        self._releases = None

    def admins(self):
        if self._admins is None:
            try:
                self._admins = admins()
            except Exception:
                logger.exception("administrators not read")
                self._admins = set()
        return self._admins

    def releases(self):
        if self._releases is None:
            self._releases = contacts.version_info()
        return self._releases


def handler(event, context):
    from boto3.dynamodb.conditions import Key

    if not mail_on():
        return {"users": 0}
    now = datetime.now(timezone.utc)
    run = Run()
    users, mails = 0, 0
    kwargs = {"KeyConditionExpression": Key("pk").eq("NOTIFY")}
    while True:
        page = contacts.table().query(**kwargs)
        for entry in page.get("Items", []):
            users += 1
            try:
                mails += len(notify_user(entry["sk"], now, run))
            except Exception:
                logger.exception("notifications of %s failed", entry["sk"])
        if not page.get("LastEvaluatedKey"):
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    logger.info("notifications: %s users, %s mails", users, mails)
    return {"users": users, "mails": mails}
