"""SMTP email delivery for one-time account verification codes."""

from email.message import EmailMessage
import smtplib
import ssl


class EmailDeliveryError(RuntimeError):
    """Raised when verification mail cannot be sent with configured SMTP."""


def send_verification_code(
    *, recipient: str, code: str, host: str, port: int, sender: str,
    username: str, password: str, use_ssl: bool, starttls: bool,
) -> None:
    if not host or not sender:
        raise EmailDeliveryError("SMTP host and sender address are required.")
    message = EmailMessage()
    message["Subject"] = "Your AlertEye verification code"
    message["From"] = sender
    message["To"] = recipient
    message.set_content(
        f"Your AlertEye verification code is {code}. It expires in 10 minutes.\n\n"
        "If you did not request this code, you can ignore this email."
    )
    try:
        if use_ssl:
            with smtplib.SMTP_SSL(host, port, timeout=10, context=ssl.create_default_context()) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
        else:
            with smtplib.SMTP(host, port, timeout=10) as smtp:
                if starttls:
                    smtp.starttls(context=ssl.create_default_context())
                if username:
                    smtp.login(username, password)
                smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError("SMTP could not deliver the verification code.") from exc
