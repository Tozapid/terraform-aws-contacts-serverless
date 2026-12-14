"""Notifications by mail: what each user wants to hear about, and the function
that tells them.

Settings → Notifications keeps a user's choice in sk = NOTIFY of their
partition:

  rules            the reminders, each a line of the tab, with an id by
                   which the page turns it off (enabled) or deletes it:
                   scope           "active", every contact that is not
                                   hidden, or "starred", only the starred;
                   include_hidden  the hidden contacts too: marked hidden,
                                   or in a hidden group;
                   groups_mode     "any", groups do not matter; "only", the
                                   members of the groups (ids) alone;
                                   "except", all but their members. A
                                   hidden group named in "only" counts as
                                   chosen on purpose: its members are not
                                   hidden for the rule. A group deleted
                                   since is left out;
                   kind            birthdays, anniversaries (the dates
                                   labelled "anniversary"), dates (every
                                   other date of the cards) or any (all of
                                   them);
                   hidden_dates    the dates kept out of the calendars of
                                   Google and Apple too (a hidden birthday,
                                   a date marked hidden);
                   days            how many days before; 0 is the day itself;
  sync_errors      the mail about a sync with Google or iCloud that fails
                   (contacts.send_sync_alert); on unless turned off;
  sent             the local day of the last reminder, so that it does not
                   come twice.

A user with a rule that is on is also listed under pk = NOTIFY, sk = <email>,
so that the function that EventBridge Scheduler wakes every hour reads that list
instead of the whole table. At REMINDER_HOUR (9:00) in the user's time zone,
which Settings → Display keeps in sk = SETTINGS (UTC without one), the user
gets one mail with every event that some rule of theirs makes
due, each once, none on a day without events. 29 February falls on the 28th in other years. Mails go through SES from SENDER, in the language the user picked on the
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

SCOPES = ("active", "starred")
GROUP_MODES = ("any", "only", "except")
GROUPS_PER_RULE = 20
KINDS = ("any", "birthdays", "anniversaries", "dates")
DAYS_MAX = 365
RULES_MAX = 30
RULE_ID_RE = re.compile(r"^[0-9a-f]{8}$")
DEFAULTS = {"rules": [], "sync_errors": True}
REMINDER_HOUR = 9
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


def clean_rules(owner, value, before):
    """The rules the page sends, checked; a rule without an id is new."""
    if not isinstance(value, list) or len(value) > RULES_MAX:
        raise bad("rules")
    known = {rule["id"] for rule in before}
    # Groups the rules had keep their ids after the group is deleted; a new
    # one has to exist.
    groups = {group["id"] for group in contacts.group_items(owner)} | {group for rule in before for group in rule.get("groups") or []}
    rules, seen = [], set()
    for entry in value:
        if not isinstance(entry, dict):
            raise bad("rules")
        scope, kind, days = entry.get("scope"), entry.get("kind"), entry.get("days")
        enabled, include_hidden = entry.get("enabled", True), entry.get("include_hidden", False)
        hidden_dates = entry.get("hidden_dates", False)
        mode, chosen = entry.get("groups_mode", "any"), entry.get("groups", [])
        if scope not in SCOPES or kind not in KINDS or mode not in GROUP_MODES:
            raise bad("rules")
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= DAYS_MAX:
            raise bad("days")
        if not all(isinstance(flag, bool) for flag in (enabled, include_hidden, hidden_dates)):
            raise bad("rules")
        if not isinstance(chosen, list) or len(chosen) > GROUPS_PER_RULE or any(group not in groups for group in chosen):
            raise bad("groups")
        chosen = sorted(set(chosen))
        if (mode == "any") != (not chosen):
            raise bad("groups")
        rule_id = entry.get("id")
        if rule_id is None or rule_id not in known or not RULE_ID_RE.fullmatch(str(rule_id)):
            rule_id = secrets.token_hex(4)
        key = (scope, include_hidden, mode, tuple(chosen), kind, hidden_dates, days)
        if key in seen:
            raise contacts.ApiError(409, "notification_exists")
        seen.add(key)
        rules.append({"id": rule_id, "scope": scope, "include_hidden": include_hidden, "groups_mode": mode, "groups": chosen,
                      "kind": kind, "hidden_dates": hidden_dates, "days": days, "enabled": enabled})
    return rules


def save(owner, payload):
    if not isinstance(payload, dict):
        raise contacts.ApiError(400, "bad_json_object")
    item = prefs_item(owner)
    found = prefs(owner, item)
    if "rules" in payload:
        found["rules"] = clean_rules(owner, payload["rules"], found["rules"])
    if "sync_errors" in payload:
        if not isinstance(payload["sync_errors"], bool):
            raise bad("sync_errors")
        found["sync_errors"] = payload["sync_errors"]
    # A new time zone may make today's reminder due again; "sent" keeps it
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
    """(kind, label, month, day, year or None, hidden) of every birthday and
    date of a card; hidden: kept out of the calendars of Google and Apple."""
    found = []

    def add(value, kind, label, hidden):
        match = contacts.DATE_RE.fullmatch(value or "")
        if match:
            found.append((kind, label, int(match.group(2)), int(match.group(3)), None if match.group(1) == "-" else int(match.group(1)), hidden))

    add(item.get("birthday"), "birthdays", "birthday", False)
    add(item.get("hidden_birthday"), "birthdays", "birthday", True)
    for entry in item.get("dates") or []:
        label = entry.get("label") or "other"
        add(entry.get("value"), kind_of(label), label, bool(entry.get("hidden")))
    return found


def date_matches(rule, kind, hidden):
    if hidden and not rule.get("hidden_dates"):
        return False
    return rule["kind"] in ("any", kind)


def falls_on(month, day, when):
    if (month, day) == (when.month, when.day):
        return True
    # 29 February on the 28th when the year has none.
    leap = when.year % 4 == 0 and (when.year % 100 != 0 or when.year % 400 == 0)
    return (month, day) == (2, 29) and (when.month, when.day) == (2, 28) and not leap


class Groups:
    """The groups of a user, read once for all their rules: the members
    (CardDAV UIDs) of each, and which are hidden."""

    def __init__(self, owner):
        items = contacts.group_items(owner)
        self.members = {group["id"]: set(group.get("members") or []) for group in items}
        self.hidden = {group["id"] for group in items if group.get("hidden")}

    def hiding(self, uid, chosen=()):
        """Whether a hidden group other than the chosen ones has the card."""
        return any(uid in self.members[group] for group in self.hidden if group not in chosen)

    def has(self, uid, chosen):
        return any(uid in self.members.get(group, ()) for group in chosen)


def matches(rule, item, uid, groups):
    if rule["scope"] == "starred" and not item.get("starred"):
        return False
    chosen = rule.get("groups") or []
    mode = rule.get("groups_mode", "any")
    if mode == "only" and not groups.has(uid, chosen):
        return False
    if mode == "except" and groups.has(uid, chosen):
        return False
    if rule.get("include_hidden"):
        return True
    # A hidden group chosen in "only" was chosen on purpose.
    return not item.get("hidden") and not groups.hiding(uid, chosen if mode == "only" else ())


def upcoming(owner, rules, today):
    """Every event that one of the rules makes due today: a list of
    (days, date, name, kind, label, year) by day and name, each once."""
    if not rules:
        return []
    groups = Groups(owner)
    fields = ["id", "uid", "prefix", "first", "middle", "last", "suffix", "company", "nickname", "emails", "phones",
              "birthday", "hidden_birthday", "dates", "starred", "hidden"]
    found = {}
    for item in contacts.all_current(owner, fields):
        events = card_events(item)
        if not events:
            continue
        uid = contacts.dav_uid(item)
        name = vcard.display_name(item) or contacts.first_value(item) or "—"
        for rule in rules:
            if not matches(rule, item, uid, groups):
                continue
            when = today + timedelta(days=rule["days"])
            for kind, label, month, day, year, hidden in events:
                if date_matches(rule, kind, hidden) and falls_on(month, day, when):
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


def send(owner, language, subject, text):
    sender = os.environ.get("SENDER", "")
    if not sender or contacts.demo():
        return False
    words = contacts.ALERT_TEXT[language]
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


def reminder(owner, found, today, language):
    """Mails the events due; whether a mail went."""
    events = upcoming(owner, active_rules(found), today)
    if not events:
        return False
    words = TEXT[language]
    first = events[0][2]
    subject = words["subject.one"].format(first=first) if len(events) == 1 else words["subject.many"].format(first=first, count=len(events) - 1)
    return send(owner, language, subject, "\n\n".join([words["intro"], digest(words, events), words["settings"].format(site=site())]))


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
    language = contacts.user_language(owner)
    words = TEXT[language]
    events = upcoming(owner, active_rules(found), local_now(contacts.user_settings(owner)["timezone"]).date())
    intro = words["test.intro"] if events else words["test.none"]
    text = "\n\n".join(part for part in (intro, digest(words, events) if events else "", words["settings"].format(site=site())) if part)
    contacts.table().put_item(Item={**item, "pk": contacts.user_pk(owner), "sk": "NOTIFY", "test_at": now})
    if not send(owner, language, words["test.subject"], text):
        raise contacts.ApiError(502, "notifications_failed")
    return {"sent": True}


# The schedule -----------------------------------------------------------------------

def local_now(zone, now=None):
    now = now or datetime.now(timezone.utc)
    if not zone:
        return now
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
    local = local_now(contacts.user_settings(owner)["timezone"], now)
    today = local.date().isoformat()
    if local.hour != REMINDER_HOUR or item.get("sent") == today:
        return False
    mailed = reminder(owner, found, local.date(), contacts.user_language(owner))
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
