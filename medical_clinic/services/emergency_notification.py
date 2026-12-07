import os
import smtplib
import ssl
from datetime import datetime, timezone
from email.message import EmailMessage


class EmergencyNotificationError(Exception):
    pass


def send_emergency_alert(triggering_message):
    smtp_host = os.getenv("SMTP_HOST")
    alert_recipient = os.getenv("EMERGENCY_ALERT_TO")
    sender = os.getenv("SMTP_FROM")
    smtp_port = os.getenv("SMTP_PORT", "587")
    smtp_username = os.getenv("SMTP_USERNAME")
    smtp_password = os.getenv("SMTP_PASSWORD")

    missing_settings = [
        name
        for name, value in (
            ("SMTP_HOST", smtp_host),
            ("EMERGENCY_ALERT_TO", alert_recipient),
            ("SMTP_FROM", sender),
        )
        if not value
    ]
    if missing_settings:
        raise EmergencyNotificationError(
            "Missing required email settings: "
            + ", ".join(missing_settings)
        )

    if any(
        "\r" in value or "\n" in value
        for value in (alert_recipient, sender)
    ):
        raise EmergencyNotificationError(
            "Email sender and recipient settings must not contain newlines."
        )

    if bool(smtp_username) != bool(smtp_password):
        raise EmergencyNotificationError(
            "SMTP_USERNAME and SMTP_PASSWORD must both be configured."
        )

    try:
        port = int(smtp_port)
    except ValueError as error:
        raise EmergencyNotificationError(
            "SMTP_PORT must be a valid port number."
        ) from error

    if not 1 <= port <= 65535:
        raise EmergencyNotificationError(
            "SMTP_PORT must be between 1 and 65535."
        )

    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    email = EmailMessage()
    email["Subject"] = "Emergency alert from clinic assistant"
    email["From"] = sender
    email["To"] = alert_recipient
    email.set_content(
        "An emergency-related message was identified at "
        f"{timestamp} UTC.\n\n"
        "Triggering message:\n"
        f"{triggering_message}\n"
    )

    try:
        with smtplib.SMTP(smtp_host, port, timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if smtp_username:
                smtp.login(smtp_username, smtp_password)
            refused_recipients = smtp.send_message(email)
            if refused_recipients:
                raise smtplib.SMTPRecipientsRefused(refused_recipients)
    except (OSError, smtplib.SMTPException) as error:
        raise EmergencyNotificationError(
            "The emergency alert email could not be sent."
        ) from error
