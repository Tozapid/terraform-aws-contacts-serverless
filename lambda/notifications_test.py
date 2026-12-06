import os
import unittest
from datetime import date, datetime, timezone

from boto3.dynamodb.conditions import Key

import contacts
import contacts_test as fakes
import notifications

OWNER = fakes.OWNER
OTHER = fakes.OTHER


def rule(scope="all", kind="birthdays", days=0, **extra):
    return {"scope": scope, "kind": kind, "days": days, **extra}


class NotificationsTest(unittest.TestCase):
    # The fakes and helpers of the API tests, without their tests.
    call = fakes.ApiTest.call
    create = fakes.ApiTest.create

    def setUp(self):
        fakes.ApiTest.setUp(self)
        self.ses = fakes.FakeSes()
        contacts._ses = self.ses
        self.locale = {}
        self.cognito.admin_get_user = lambda UserPoolId, Username: {
            "Username": Username, "UserAttributes": [{"Name": "locale", "Value": self.locale[Username]}] if Username in self.locale else []}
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
        self.assertEqual((data["rules"], data["sync_errors"], data["hour"], data["mail"]), ([], True, 9, True))
        for bad in ({"rules": [rule(scope="favourite")]}, {"rules": [rule(kind="weddings")]}, {"rules": [rule(days=-1)]},
                    {"rules": [rule(days=366)]}, {"rules": [rule(days=True)]}, {"rules": [rule(enabled="yes")]},
                    {"rules": "x"}, {"hour": 24}, {"sync_errors": "no"}, {"timezone": "../etc"}):
            status, data = self.call("PUT", "/api/notifications", bad)
            self.assertEqual((status, data["code"]), (400, "bad_notifications"), bad)
        status, data = self.call("PUT", "/api/notifications", {"rules": [rule(), rule(enabled=False)]})
        self.assertEqual((status, data["code"]), (409, "notification_exists"))

    def test_rules_keep_their_ids_and_can_be_turned_off_or_deleted(self):
        data = self.save(rules=[rule(), rule(scope="starred", kind="dates", days=5)])
        first, second = data["rules"]
        self.assertTrue(first["enabled"])
        self.assertIn(("NOTIFY", OWNER), self.table.items)
        data = self.save(rules=[{**first, "enabled": False}, second])
        self.assertEqual([(r["id"], r["enabled"]) for r in data["rules"]], [(first["id"], False), (second["id"], True)])
        # Only rules that are off: not on the schedule.
        self.save(rules=[{**first, "enabled": False}])
        self.assertNotIn(("NOTIFY", OWNER), self.table.items)
        self.assertEqual(self.save(rules=[])["rules"], [])

    def test_reminder_at_the_users_hour(self):
        self.create(birthday="1990-12-07")
        self.create(first="Иван", birthday="--12-09", starred=True)
        self.create(first="Олег", dates=[{"label": "anniversary", "value": "2016-12-07"}, {"label": "Знакомство", "value": "--12-07", "hidden": True}])
        self.save(rules=[rule(days=1), rule(kind="anniversaries", days=1), rule(kind="dates", days=1), rule(scope="starred", days=3)],
                  hour=9, timezone="Europe/Moscow")
        self.locale[OWNER] = "ru"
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

    def test_scopes_and_one_line_per_event(self):
        self.create(first="Обычный", birthday="1990-12-06")
        self.create(first="Избранный", birthday="1990-12-06", starred=True)
        self.create(first="Скрытый", birthday="1990-12-06", hidden=True)

        def names(*scopes):
            return [event[2] for event in notifications.upcoming(OWNER, [rule(scope=scope) for scope in scopes], date(2026, 12, 6))]

        self.assertEqual(names("starred"), ["Избранный Петрова"])
        self.assertEqual(names("hidden"), ["Скрытый Петрова"])
        # Two rules that name one event: it is told once.
        self.assertEqual(names("all", "starred"), ["Избранный Петрова", "Обычный Петрова", "Скрытый Петрова"])

    def test_a_card_in_a_hidden_group_is_hidden(self):
        made = self.create(first="Вера", birthday="1990-12-06")
        status, group = self.call("POST", "/api/groups", {"name": "Тайные", "members": [made["id"]]})
        self.assertEqual(status, 201, group)
        status, group = self.call("PUT", f"/api/groups/{group['id']}", {"etag": group["etag"], "hidden": True})
        self.assertEqual((status, group.get("hidden")), (200, True), group)
        events = notifications.upcoming(OWNER, [rule(scope="hidden")], date(2026, 12, 6))
        self.assertEqual([event[2] for event in events], ["Вера Петрова"])

    def test_turned_off_rule_sends_nothing(self):
        self.create(birthday="1990-12-06")
        data = self.save(rules=[rule(), rule(days=7)])
        self.save(rules=[{**data["rules"][0], "enabled": False}, data["rules"][1]])
        self.assertEqual(self.run_hour((2026, 12, 6, 9)), [])
        self.assertEqual(self.ses.sent, [])
        self.assertEqual(notifications.prefs_item(OWNER)["sent"], "2026-12-06")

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
