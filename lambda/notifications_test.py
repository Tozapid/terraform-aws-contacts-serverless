import os
import unittest
from datetime import date, datetime, timezone

from boto3.dynamodb.conditions import Key

import contacts
import contacts_test as fakes
import notifications

OWNER = fakes.OWNER
OTHER = fakes.OTHER


def rule(scope="active", kind="birthdays", days=0, **extra):
    return {"scope": scope, "kind": kind, "days": days, **extra}


class NotificationsTest(unittest.TestCase):
    # The fakes and helpers of the API tests, without their tests.
    call = fakes.ApiTest.call
    create = fakes.ApiTest.create

    def setUp(self):
        fakes.ApiTest.setUp(self)
        self.ses = fakes.FakeSes()
        contacts._ses = self.ses
        # The Cognito attributes: locale, the language of the page.
        self.attributes = {}
        self.cognito.admin_get_user = lambda UserPoolId, Username: {
            "Username": Username, "UserAttributes": [{"Name": name, "Value": value} for name, value in self.attributes.get(Username, {}).items()]}
        os.environ.update({"SENDER": "contacts@example.com", "SITE_URL": "https://contacts.example.com", "DEMO": "false"})
        self.addCleanup(os.environ.pop, "SENDER", None)

    def save(self, **choice):
        status, data = self.call("PUT", "/api/notifications", choice)
        self.assertEqual(status, 200, data)
        return data

    def run_hour(self, when):
        now = datetime(*when, tzinfo=timezone.utc)
        return [entry["sk"] for entry in self.table.query(KeyConditionExpression=Key("pk").eq("NOTIFY"))["Items"]
                if notifications.notify_user(entry["sk"], now)]

    def test_defaults_and_validation(self):
        status, data = self.call("GET", "/api/notifications")
        self.assertEqual(status, 200)
        self.assertEqual((data["rules"], data["sync_errors"], data["mail"]), ([], True, True))
        self.assertNotIn("hour", data)
        for bad in ({"rules": [rule(scope="all")]}, {"rules": [rule(groups_mode="only")]}, {"rules": [rule(groups=["0" * 16])]},
                    {"rules": [rule(groups_mode="except", groups=["0" * 16])]}, {"rules": [rule(include_hidden="yes")]}, {"rules": [rule(hidden_dates=1)]}, {"rules": [rule(kind="hidden")]}, {"rules": [rule(kind="weddings")]}, {"rules": [rule(days=-1)]},
                    {"rules": [rule(days=366)]}, {"rules": [rule(days=True)]}, {"rules": [rule(enabled="yes")]},
                    {"rules": "x"}, {"sync_errors": "no"}):
            status, data = self.call("PUT", "/api/notifications", bad)
            self.assertEqual((status, data["code"]), (400, "bad_notifications"), bad)
        status, data = self.call("PUT", "/api/notifications", {"rules": [rule(), rule(enabled=False)]})
        self.assertEqual((status, data["code"]), (409, "notification_exists"))

    def test_rules_keep_their_ids_and_can_be_turned_off_or_deleted(self):
        data = self.save(rules=[rule(), rule(scope="starred", kind="dates", days=5, include_hidden=True)])
        first, second = data["rules"]
        self.assertTrue(first["enabled"])
        self.assertIn(("NOTIFY", OWNER), self.table.items)
        data = self.save(rules=[{**first, "enabled": False}, second])
        self.assertEqual([(r["id"], r["enabled"]) for r in data["rules"]], [(first["id"], False), (second["id"], True)])
        # Only rules that are off: not on the schedule.
        self.save(rules=[{**first, "enabled": False}])
        self.assertNotIn(("NOTIFY", OWNER), self.table.items)
        self.assertEqual(self.save(rules=[])["rules"], [])

    def test_reminder_at_nine_in_the_users_time_zone(self):
        self.create(birthday="1990-12-07")
        self.create(first="Иван", birthday="--12-09", starred=True)
        self.create(first="Олег", dates=[{"label": "anniversary", "value": "2016-12-07"}, {"label": "Знакомство", "value": "--12-07", "hidden": True}])
        self.save(rules=[rule(days=1), rule(kind="anniversaries", days=1), rule(kind="dates", days=1, hidden_dates=True), rule(scope="starred", days=3)])
        self.attributes[OWNER] = {"locale": "ru"}
        self.assertEqual(self.call("PUT", "/api/settings", {"timezone_auto": False, "timezone": "Europe/Moscow"})[0], 200)
        # 9:00 in Moscow is 6:00 UTC on 6 December.
        self.assertEqual(self.run_hour((2026, 12, 6, 5)), [])
        self.assertEqual(self.run_hour((2026, 12, 6, 6)), [OWNER])
        mail = self.ses.sent[0]
        self.assertEqual(mail["to"], [OWNER])
        self.assertEqual(mail["subject"], "Напоминание: Анна Петрова и ещё 3")
        self.assertIn("Завтра:\n• Анна Петрова — день рождения, исполнится 36\n• Олег Петрова — годовщина, 10 лет\n• Олег Петрова — Знакомство", mail["text"])
        self.assertIn("Через 3 дн., 2026-12-09:\n• Иван Петрова — день рождения\n\nНастройки → Оповещения: https://contacts.example.com", mail["text"])
        # Once a day.
        self.assertEqual(self.run_hour((2026, 12, 6, 6)), [])
        # No time zone: 9:00 UTC, the day is done then.
        self.table.delete_item(Key={"pk": "USER#" + OWNER, "sk": "SETTINGS"})
        self.run_hour((2026, 12, 7, 8))
        self.assertEqual(notifications.prefs_item(OWNER)["sent"], "2026-12-06")
        self.run_hour((2026, 12, 7, 9))
        self.assertEqual(notifications.prefs_item(OWNER)["sent"], "2026-12-07")

    def group(self, name, members, hidden=False):
        status, group = self.call("POST", "/api/groups", {"name": name, "members": [made["id"] for made in members]})
        self.assertEqual(status, 201, group)
        if hidden:
            status, group = self.call("PUT", f"/api/groups/{group['id']}", {"etag": group["etag"], "hidden": True})
            self.assertEqual(status, 200, group)
        return group["id"]

    def names(self, *rules):
        return [event[2].split()[0] for event in notifications.upcoming(OWNER, [rule(**one) for one in rules], date(2026, 12, 6))]

    def test_settings_of_the_account(self):
        status, me = self.call("GET", "/api/me")
        self.assertEqual(me["settings"], {"timezone_auto": True, "timezone": ""})
        status, data = self.call("PUT", "/api/settings", {"timezone": "Europe/Moscow"})
        self.assertEqual((status, data), (200, {"timezone_auto": True, "timezone": "Europe/Moscow"}))
        status, data = self.call("PUT", "/api/settings", {"timezone_auto": False})
        self.assertEqual(data, {"timezone_auto": False, "timezone": "Europe/Moscow"})
        for bad in ({"timezone": "Mars/Olympus"}, {"timezone": "../etc"}, {"timezone": 3}, {"timezone_auto": "yes"}):
            status, data = self.call("PUT", "/api/settings", bad)
            self.assertEqual((status, data["code"]), (400, "bad_settings"), bad)
        self.assertEqual(self.call("GET", "/api/settings", email=OTHER)[1]["timezone"], "")

    def test_starred_active_and_hidden(self):
        self.create(first="Обычный", birthday="1990-12-06")
        self.create(first="Избранный", birthday="1990-12-06", starred=True)
        self.create(first="Скрытый", birthday="1990-12-06", hidden=True)
        self.create(first="Скрытый-избранный", birthday="1990-12-06", hidden=True, starred=True)
        secret = self.create(first="В-скрытой-группе", birthday="1990-12-06")
        self.group("Тайные", [secret], hidden=True)
        self.assertEqual(self.names({"scope": "active"}), ["Избранный", "Обычный"])
        self.assertEqual(self.names({"scope": "starred"}), ["Избранный"])
        self.assertEqual(self.names({"scope": "starred", "include_hidden": True}), ["Избранный", "Скрытый-избранный"])
        self.assertEqual(self.names({"scope": "active", "include_hidden": True}),
                         ["В-скрытой-группе", "Избранный", "Обычный", "Скрытый", "Скрытый-избранный"])
        # Two rules that name one event: it is told once.
        self.assertEqual(self.names({"scope": "active"}, {"scope": "starred"}), ["Избранный", "Обычный"])

    def test_only_and_except_groups(self):
        anna = self.create(first="Анна", birthday="1990-12-06")
        boris = self.create(first="Борис", birthday="1990-12-06")
        self.create(first="Вера", birthday="1990-12-06")
        secret = self.create(first="Глеб", birthday="1990-12-06")
        family = self.group("Семья", [anna, boris])
        work = self.group("Работа", [boris])
        hidden = self.group("Тайные", [secret], hidden=True)
        self.assertEqual(self.names({"groups_mode": "only", "groups": [family]}), ["Анна", "Борис"])
        self.assertEqual(self.names({"groups_mode": "except", "groups": [work]}), ["Анна", "Вера"])
        # A hidden group chosen in "only" counts; "except" leaves it hidden.
        self.assertEqual(self.names({"groups_mode": "only", "groups": [hidden]}), ["Глеб"])
        self.assertEqual(self.names({"groups_mode": "except", "groups": [family]}), ["Вера"])
        # Through the API: the group ids are kept, a deleted group leaves
        # the rule empty.
        data = self.save(rules=[rule(groups_mode="only", groups=[family, work])])
        self.assertEqual(data["rules"][0]["groups"], sorted([family, work]))
        status, groups = self.call("GET", "/api/groups")
        etag = next(group["etag"] for group in groups["items"] if group["id"] == family)
        self.assertEqual(self.call("DELETE", f"/api/groups/{family}", params={"etag": etag})[0], 200)
        data = self.save(rules=data["rules"])
        self.assertEqual(data["rules"][0]["groups"], sorted([family, work]))
        self.assertEqual(self.names({"groups_mode": "only", "groups": [family]}), [])

    def test_turned_off_rule_sends_nothing(self):
        self.create(birthday="1990-12-06")
        data = self.save(rules=[rule(), rule(days=7)])
        self.save(rules=[{**data["rules"][0], "enabled": False}, data["rules"][1]])
        self.assertEqual(self.run_hour((2026, 12, 6, 9)), [])
        self.assertEqual(self.ses.sent, [])
        self.assertEqual(notifications.prefs_item(OWNER)["sent"], "2026-12-06")

    def test_any_and_hidden_dates(self):
        self.create(first="День", birthday="1990-12-06")
        self.create(first="Скрытый-день", hidden_birthday="1991-12-06")
        self.create(first="Годовщина", dates=[{"label": "anniversary", "value": "2010-12-06"}])
        self.create(first="Скрытая-дата", dates=[{"label": "Знакомство", "value": "--12-06", "hidden": True}])

        def kinds(kind, **extra):
            return [event[2].split()[0] for event in notifications.upcoming(OWNER, [rule(kind=kind, **extra)], date(2026, 12, 6))]

        self.assertEqual(kinds("any"), ["Годовщина", "День"])
        self.assertEqual(kinds("birthdays"), ["День"])
        self.assertEqual(kinds("dates"), [])
        # The dates kept out of the calendars, when asked for.
        self.assertEqual(kinds("any", hidden_dates=True), ["Годовщина", "День", "Скрытая-дата", "Скрытый-день"])
        self.assertEqual(kinds("birthdays", hidden_dates=True), ["День", "Скрытый-день"])
        self.assertEqual(kinds("dates", hidden_dates=True), ["Скрытая-дата"])

    def test_29_february(self):
        self.create(birthday="2000-02-29")
        rules = [rule()]
        self.assertEqual(len(notifications.upcoming(OWNER, rules, date(2027, 2, 28))), 1)
        self.assertEqual(len(notifications.upcoming(OWNER, rules, date(2028, 2, 28))), 0)
        self.assertEqual(len(notifications.upcoming(OWNER, rules, date(2028, 2, 29))), 1)

    def test_sync_errors_can_be_turned_off(self):
        self.assertTrue(contacts.send_sync_alert(OWNER, "google", "error", "500"))
        self.save(sync_errors=False)
        self.assertFalse(contacts.send_sync_alert(OWNER, "google", "error", "500"))
        self.assertEqual(len(self.ses.sent), 1)

    def test_test_mail(self):
        status, data = self.call("POST", "/api/notifications/test")
        self.assertEqual((status, data), (200, {"sent": True}))
        self.assertEqual(self.ses.sent[0]["subject"], "Test of the notifications")
        self.assertIn("No reminder is due now", self.ses.sent[0]["text"])
        status, data = self.call("POST", "/api/notifications/test")
        self.assertEqual((status, data["code"]), (429, "notifications_wait"))
        os.environ["SENDER"] = ""
        status, data = self.call("POST", "/api/notifications/test", email=OTHER)
        self.assertEqual((status, data["code"]), (409, "notifications_off"))

    def test_handler_without_sender_does_nothing(self):
        self.save(rules=[rule()])
        os.environ["SENDER"] = ""
        self.assertEqual(notifications.handler({}, None), {"users": 0})

    def test_deleted_user_leaves_the_schedule(self):
        self.save(rules=[rule()])
        self.cognito.users[OWNER] = {"Username": OWNER}
        contacts.delete_user(OWNER)
        self.assertNotIn(("NOTIFY", OWNER), self.table.items)


if __name__ == "__main__":
    unittest.main()
