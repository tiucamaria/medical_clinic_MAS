import os
import smtplib
import unittest
from unittest.mock import patch

from services.emergency_notification import (
    EmergencyNotificationError,
    send_emergency_alert,
)


class EmergencyNotificationTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(
            os.environ,
            {
                "SMTP_HOST": "smtp.example.test",
                "SMTP_PORT": "587",
                "SMTP_FROM": "clinic@example.test",
                "SMTP_USERNAME": "clinic-user",
                "SMTP_PASSWORD": "test-password",
                "EMERGENCY_ALERT_TO": "doctor@example.test",
            },
            clear=True,
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)

    @patch("services.emergency_notification.smtplib.SMTP")
    def test_sends_alert_over_tls_with_only_triggering_message(self, smtp_class):
        smtp = smtp_class.return_value.__enter__.return_value
        smtp.send_message.return_value = {}

        send_emergency_alert("I am having severe chest pain.")

        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("clinic-user", "test-password")
        sent_email = smtp.send_message.call_args.args[0]
        self.assertEqual(sent_email["To"], "doctor@example.test")
        self.assertIn("severe chest pain", sent_email.get_content())
        self.assertNotIn("previous conversation", sent_email.get_content())

    def test_missing_recipient_raises_configuration_error(self):
        os.environ.pop("EMERGENCY_ALERT_TO")

        with self.assertRaisesRegex(
            EmergencyNotificationError, "EMERGENCY_ALERT_TO"
        ):
            send_emergency_alert("Emergency")

    @patch(
        "services.emergency_notification.smtplib.SMTP",
        side_effect=smtplib.SMTPException("delivery failed"),
    )
    def test_smtp_failure_is_reported_as_notification_error(self, _smtp_class):
        with self.assertRaisesRegex(
            EmergencyNotificationError, "could not be sent"
        ):
            send_emergency_alert("Emergency")

    @patch("services.emergency_notification.smtplib.SMTP")
    def test_refused_recipient_is_reported_as_delivery_failure(self, smtp_class):
        smtp = smtp_class.return_value.__enter__.return_value
        smtp.send_message.return_value = {
            "doctor@example.test": (550, b"mailbox unavailable")
        }

        with self.assertRaisesRegex(
            EmergencyNotificationError, "could not be sent"
        ):
            send_emergency_alert("Emergency")


if __name__ == "__main__":
    unittest.main()
