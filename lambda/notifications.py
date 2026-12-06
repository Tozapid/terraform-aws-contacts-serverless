"""Notifications by mail: what each user wants to hear about, and the function
that tells them.

Settings → Notifications keeps a user's choice in sk = NOTIFY of their
partition:

  rules            the reminders, each a line of the tab: which contacts
                   (scope: all, starred or hidden), which events of the
                   calendar of the page (kind: birthdays, anniversaries, the
                   dates labelled "anniversary", or dates, every other date
                   of the cards), how many days before (days: 0 is the day
                   itself), and whether it is on (enabled); with an id, by
                   which the page turns it off or deletes it;
  hour, timezone   when the reminder comes: the hour of the day in the time
                   zone of the user's browser;
  sync_errors      the mail about a sync with Google or iCloud that fails
                   (contacts.send_sync_alert); on unless turned off;
  sent             the local day of the last reminder, so that it does not
                   come twice.

A user with a rule that is on is also listed under pk = NOTIFY, sk = <email>,
so that the function that EventBridge wakes every hour reads that list
instead of the whole table. A user whose hour it is gets one mail with every
event that some rule of theirs makes due, none on a day without events. The
calendar of the page is the reference: an event kept out of the calendars of
Google and Apple is reminded of too, and 29 February falls on the 28th in
other years. A hidden contact is one marked hidden or in a hidden group.
Mails go through SES from SENDER, in the language the user picked on the
page; without SENDER (the demo) nothing is sent.
"""

import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import contacts
import vcard

logger = logging.getLogger()
logger.setLevel(logging.INFO)

SCOPES = ("all", "starred", "hidden")
KINDS = ("birthdays", "anniversaries", "dates")
DAYS_MAX = 365
RULES_MAX = 30
RULE_ID_RE = re.compile(r"^[0-9a-f]{8}$")
DEFAULTS = {"rules": [], "hour": 9, "timezone": "UTC", "sync_errors": True}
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
        "test.none": "This is a test: the mails of the address book reach you. No reminder is due now.",
        "test.intro": "This is a test: the mails of the address book reach you.",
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
        "test.none": "Это проверка: письма адресной книги до вас доходят. Сейчас напоминать не о чем.",
        "test.intro": "Это проверка: письма адресной книги до вас доходят.",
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
        "test.none": "Ceci est un test : les mails du carnet d’adresses vous parviennent. Aucun rappel n’est prévu maintenant.",
        "test.intro": "Ceci est un test : les mails du carnet d’adresses vous parviennent.",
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
        "test.none": "Questa è una prova: le mail della rubrica ti arrivano. Nessun promemoria è previsto ora.",
        "test.intro": "Questa è una prova: le mail della rubrica ti arrivano.",
    },
}


# The settings -----------------------------------------------------------------------

def prefs_item(owner):
    return contacts.table().get_item(Key={"pk": contacts.user_pk(owner), "sk": "NOTIFY"}, ConsistentRead=True).get("Item") or {}


def prefs(owner, item=None):
    """The user's choice, with the defaults for what they never chose."""
    item = prefs_item(owner) if item is None else item
    found = {key: contacts.plain(item[key]) if key in item else value for key, value in DEFAULTS.items()}
    found["rules"] = [dict(rule) for rule in found["rules"] or []]
    return found


def active_rules(found):
    return [rule for rule in found["rules"] if rule.get("enabled")]


def public_state(owner):
    return {**prefs(owner), "mail": mail_on()}


def mail_on():
    return bool(os.environ.get("SENDER")) and not contacts.demo()


def bad(detail):
    return contacts.ApiError(400, "bad_notifications", detail)


def clean_rules(value, before):
    """The rules the page sends, checked; a rule without an id is new."""
    if not isinstance(value, list) or len(value) > RULES_MAX:
        raise bad("rules")
    known = {rule["id"] for rule in before}
    rules, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict):
            raise bad("rules")
        scope, kind, days, enabled = entry.get("scope"), entry.get("kind"), entry.get("days"), entry.get("enabled", True)
        if scope not in SCOPES or kind not in KINDS:
            raise bad("rules")
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= DAYS_MAX:
            raise bad("days")
        if not isinstance(enabled, bool):
            raise bad("rules")
        rule_id = entry.get("id")
        if rule_id is None or rule_id not in known or not RULE_ID_RE.fullmatch(str(rule_id)):
            rule_id = secrets.token_hex(4)
        if (scope, kind, days) in seen:
            raise contacts.ApiError(409, "notification_exists")
        seen.add((scope, kind, days))
        rules.append({"id": rule_id, "scope": scope, "kind": kind, "days": days, "enabled": enabled})
    return rules


def save(owner, payload):
    if not isinstance(payload, dict):
        raise contacts.ApiError(400, "bad_json_object")
    item = prefs_item(owner)
    found = prefs(owner, item)
    if "rules" in payload:
        found["rules"] = clean_rules(payload["rules"], found["rules"])
    if "sync_errors" in payload:
        if not isinstance(payload["sync_errors"], bool):
            raise bad("sync_errors")
        found["sync_errors"] = payload["sync_errors"]
    if "hour" in payload:
        hour = payload["hour"]
        if isinstance(hour, bool) or not isinstance(hour, int) or not 0 <= hour <= 23:
            raise bad("hour")
        found["hour"] = hour
    if "timezone" in payload:
        zone = payload["timezone"]
        if not isinstance(zone, str) or len(zone) > 64 or not TIMEZONE_RE.fullmatch(zone):
            raise bad("timezone")
        found["timezone"] = zone
    # A new hour or zone may make today's reminder due again; "sent" keeps it
    # from coming twice.
    record = {**found, "pk": contacts.user_pk(owner), "sk": "NOTIFY", "at": contacts.now_iso()}
    for key in ("sent", "test_at"):
        if key in item:
            record[key] = item[key]
    contacts.table().put_item(Item=record)
    if active_rules(found):
        contacts.table().put_item(Item={"pk": "NOTIFY", "sk": owner, "at": contacts.now_iso()})
    else:
        contacts.table().delete_item(Key={"pk": "NOTIFY", "sk": owner})
    return public_state(owner)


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


def in_scope(scope, item, hidden):
    if scope == "starred":
        return bool(item.get("starred"))
    if scope == "hidden":
        return contacts.is_hidden(item, hidden)
    return True


def upcoming(owner, rules, today):
    """Every event that one of the rules makes due today: a list of
    (days, date, name, kind, label, year) by day and name, each once."""
    if not rules:
        return []
    hidden = contacts.hidden_uids(owner) if any(rule["scope"] == "hidden" for rule in rules) else frozenset()
    fields = ["id", "uid", "prefix", "first", "middle", "last", "suffix", "company", "nickname", "emails", "phones",
              "birthday", "hidden_birthday", "dates", "starred", "hidden"]
    found = {}
    for item in contacts.all_current(owner, fields):
        name = vcard.display_name(item) or contacts.first_value(item) or "—"
        events = card_events(item)
        for rule in rules:
            if not in_scope(rule["scope"], item, hidden):
                continue
            when = today + timedelta(days=rule["days"])
            for kind, label, month, day, year in events:
                if kind == rule["kind"] and falls_on(month, day, when):
                    # Two rules may name one event: it is told once.
                    found[(item.get("id"), kind, label, month, day, rule["days"])] = (rule["days"], when, name, kind, label, year)
    return sorted(found.values(), key=lambda event: (event[0], event[2].casefold(), event[4]))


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
    events = upcoming(owner, active_rules(found), today)
    if not events:
        return False
    words = TEXT[contacts.user_language(owner)]
    first = events[0][2]
    subject = words["subject.one"].format(first=first) if len(events) == 1 else words["subject.many"].format(first=first, count=len(events) - 1)
    return send(owner, subject, "\n\n".join([words["intro"], digest(words, events), words["settings"].format(site=site())]))


def test(owner):
    """Settings → Notifications → Send a test mail: the reminder of today,
    whatever the hour, or a word that the mails arrive."""
    if not mail_on():
        raise contacts.ApiError(409, "notifications_off")
    item = prefs_item(owner)
    now = int(datetime.now(timezone.utc).timestamp())
    if now - contacts.as_int(item.get("test_at")) < TEST_SECONDS:
        raise contacts.ApiError(429, "notifications_wait")
    found = prefs(owner, item)
    words = TEXT[contacts.user_language(owner)]
    events = upcoming(owner, active_rules(found), local_now(found["timezone"]).date())
    intro = words["test.intro"] if events else words["test.none"]
    text = "\n\n".join(part for part in (intro, digest(words, events) if events else "", words["settings"].format(site=site())) if part)
    contacts.table().put_item(Item={**item, "pk": contacts.user_pk(owner), "sk": "NOTIFY", "test_at": now})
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


def notify_user(owner, now):
    """The reminder of one user, if this is their hour; whether it was mailed."""
    item = prefs_item(owner)
    found = prefs(owner, item)
    if not active_rules(found):
        contacts.table().delete_item(Key={"pk": "NOTIFY", "sk": owner})
        return False
    local = local_now(found["timezone"], now)
    today = local.date().isoformat()
    if local.hour != found["hour"] or item.get("sent") == today:
        return False
    mailed = reminder(owner, found, local.date())
    # A day without events is done too.
    contacts.table().put_item(Item={**prefs_item(owner), "sent": today})
    return mailed


def handler(event, context):
    from boto3.dynamodb.conditions import Key

    if not mail_on():
        return {"users": 0}
    now = datetime.now(timezone.utc)
    users, mails = 0, 0
    kwargs = {"KeyConditionExpression": Key("pk").eq("NOTIFY")}
    while True:
        page = contacts.table().query(**kwargs)
        for entry in page.get("Items", []):
            users += 1
            try:
                mails += notify_user(entry["sk"], now)
            except Exception:
                logger.exception("notifications of %s failed", entry["sk"])
        if not page.get("LastEvaluatedKey"):
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    logger.info("notifications: %s users, %s mails", users, mails)
    return {"users": users, "mails": mails}
