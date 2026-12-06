import os
import unittest
from datetime import date, datetime, timezone

import contacts
import contacts_test as fakes
import notifications

OWNER = fakes.OWNER
OTHER = fakes.OTHER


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

    def save(self, admin=False, **choice):
        status, data = self.call("PUT", "/api/notifications", choice, admin=admin)
        self.assertEqual(status, 200, data)
        return data

    def run_hour(self, when):
        now = datetime(*when, tzinfo=timezone.utc)
        sent = []
        run = notifications.Run()
        for entry in self.table.query(KeyConditionExpression=fakes_key("NOTIFY"))["Items"]:
            sent += notifications.notify_user(entry["sk"], now, run)
        return sent

    def test_defaults_and_validation(self):
        status, data = self.call("GET", "/api/notifications")
        self.assertEqual(status, 200)
        self.assertEqual((data["birthdays"], data["sync_errors"], data["days"], data["mail"]), (False, True, [0], True))
        self.assertNotIn("releases", data)
        for bad in ({"days": [2]}, {"days": []}, {"hour": 24}, {"hour": True}, {"birthdays": "yes"}, {"timezone": "../etc"}):
            status, data = self.call("PUT", "/api/notifications", bad)
            self.assertEqual((status, data["code"]), (400, "bad_notifications"), bad)
        # Only an administrator hears about releases.
        self.assertNotIn("releases", self.save(releases=True))
        self.assertFalse(notifications.prefs(OWNER)["releases"])
        self.assertTrue(self.save(admin=True, releases=True)["releases"])

    def test_the_schedule_lists_only_who_wants_something(self):
        self.save(birthdays=True)
        self.assertIn(("NOTIFY", OWNER), self.table.items)
        self.save(birthdays=False, sync_errors=False)
        self.assertNotIn(("NOTIFY", OWNER), self.table.items)

    def test_reminder_at_the_users_hour(self):
        self.create(birthday="1990-12-07")
        self.create(first="Иван", birthday="--12-09", starred=True)
        self.create(first="Олег", dates=[{"label": "anniversary", "value": "2016-12-07"}, {"label": "Знакомство", "value": "--12-07", "hidden": True}])
        self.save(birthdays=True, anniversaries=True, dates=True, days=[1, 3], hour=9, timezone="Europe/Moscow")
        self.locale[OWNER] = "ru"
        # 9:00 in Moscow is 6:00 UTC on 6 December.
        self.assertEqual(self.run_hour((2026, 12, 6, 5)), [])
        self.assertEqual(self.run_hour((2026, 12, 6, 6)), ["reminder"])
        mail = self.ses.sent[0]
        self.assertEqual(mail["to"], [OWNER])
        self.assertEqual(mail["subject"], "Напоминание: Анна Петрова и ещё 3")
        self.assertIn("Завтра:\n• Анна Петрова — день рождения, исполнится 36\n• Олег Петрова — годовщина, 10 лет\n• Олег Петрова — Знакомство", mail["text"])
        self.assertIn("Через 3 дн., 2026-12-09:\n• Иван Петрова — день рождения\n\nНастройки → Оповещения: https://contacts.example.com", mail["text"])
        # Once a day.
        self.assertEqual(self.run_hour((2026, 12, 6, 6)), [])
        # Only the starred cards.
        self.save(starred_only=True, days=[0])
        self.assertEqual(self.run_hour((2026, 12, 9, 6)), ["reminder"])
        self.assertEqual(self.ses.sent[-1]["subject"], "Напоминание: Иван Петрова")

    def test_no_events_no_mail(self):
        self.create(birthday="1990-05-04")
        self.save(birthdays=True)
        self.assertEqual(self.run_hour((2026, 12, 6, 9)), [])
        self.assertEqual(self.ses.sent, [])
        self.assertEqual(notifications.prefs_item(OWNER)["sent"], "2026-12-06")

    def test_29_february(self):
        self.create(birthday="2000-02-29")
        found = notifications.prefs(OWNER)
        found["birthdays"] = True
        self.assertEqual(len(notifications.upcoming(OWNER, found, date(2027, 2, 28))), 1)
        self.assertEqual(len(notifications.upcoming(OWNER, found, date(2028, 2, 28))), 0)
        self.assertEqual(len(notifications.upcoming(OWNER, found, date(2028, 2, 29))), 1)

    def test_sync_errors_can_be_turned_off(self):
        self.assertTrue(contacts.send_sync_alert(OWNER, "google", "error", "500"))
        self.save(sync_errors=False)
        self.assertFalse(contacts.send_sync_alert(OWNER, "google", "error", "500"))
        self.assertEqual(len(self.ses.sent), 1)

    def test_release_mail_once_to_administrators(self):
        self.cognito.groups["admins"].add(OWNER)
        self.save(admin=True, releases=True, hour=9)
        info = {"version": "v0.8.3", "url": "https://github.com/o/r/releases", "newer": [{"version": "v0.9.0", "url": "https://github.com/o/r/releases/tag/v0.9.0"}]}
        contacts.version_info = lambda: info
        self.addCleanup(setattr, contacts, "version_info", ORIGINAL_VERSION_INFO)
        self.assertEqual(self.run_hour((2026, 12, 6, 9)), ["release"])
        self.assertEqual(self.ses.sent[0]["subject"], "A new version of the address book: v0.9.0")
        self.assertEqual(self.run_hour((2026, 12, 7, 9)), [])
        # No longer an administrator: no mail.
        info["newer"] = [{"version": "v0.9.1", "url": ""}]
        self.cognito.groups["admins"].clear()
        self.assertEqual(self.run_hour((2026, 12, 8, 9)), [])

    def test_test_mail(self):
        status, data = self.call("POST", "/api/notifications/test")
        self.assertEqual((status, data), (200, {"sent": True}))
        self.assertEqual(self.ses.sent[0]["subject"], "Test of the notifications")
        status, data = self.call("POST", "/api/notifications/test")
        self.assertEqual((status, data["code"]), (429, "notifications_wait"))
        os.environ["SENDER"] = ""
        status, data = self.call("POST", "/api/notifications/test", email=OTHER)
        self.assertEqual((status, data["code"]), (409, "notifications_off"))

    def test_handler_without_sender_does_nothing(self):
        self.save(birthdays=True)
        os.environ["SENDER"] = ""
        self.assertEqual(notifications.handler({}, None), {"users": 0})

    def test_deleted_user_leaves_the_schedule(self):
        self.save(birthdays=True)
        self.cognito.users[OWNER] = {"Username": OWNER}
        contacts.delete_user(OWNER)
        self.assertNotIn(("NOTIFY", OWNER), self.table.items)


ORIGINAL_VERSION_INFO = contacts.version_info


def fakes_key(pk):
    from boto3.dynamodb.conditions import Key

    return Key("pk").eq(pk)


if __name__ == "__main__":
    unittest.main()
