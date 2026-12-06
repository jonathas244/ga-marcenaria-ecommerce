"""Notificações opcionais por e-mail e WhatsApp Cloud API."""
import json
import os
import re
import smtplib
import urllib.request
from email.message import EmailMessage


def _digits(value):
    return re.sub(r"\D", "", value or "")


def send_customer_notifications(app, email, phone, subject, message):
    """Envia notificações se SMTP/WhatsApp estiverem configurados; não desfaz pedidos."""
    if email and os.getenv("MAIL_SERVER") and os.getenv("MAIL_USERNAME") and os.getenv("MAIL_PASSWORD"):
        try:
            mail = EmailMessage()
            mail["Subject"] = subject
            mail["From"] = os.getenv("MAIL_FROM") or os.getenv("MAIL_USERNAME")
            mail["To"] = email
            mail.set_content(message)
            host = os.getenv("MAIL_SERVER")
            port = int(os.getenv("MAIL_PORT", "587"))
            with smtplib.SMTP(host, port, timeout=15) as smtp:
                if os.getenv("MAIL_USE_TLS", "true").lower() == "true":
                    smtp.starttls()
                smtp.login(os.getenv("MAIL_USERNAME"), os.getenv("MAIL_PASSWORD"))
                smtp.send_message(mail)
        except Exception:
            app.logger.exception("Falha ao enviar notificação por e-mail para %s", email)

    token = os.getenv("WHATSAPP_ACCESS_TOKEN")
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID")
    digits = _digits(phone)
    if digits and token and phone_number_id:
        if len(digits) in (10, 11):
            digits = "55" + digits
        try:
            version = os.getenv("WHATSAPP_API_VERSION", "v22.0")
            url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": digits,
                "type": "text",
                "text": {"preview_url": False, "body": message[:4000]},
            }
            request = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=15) as response:
                response.read()
        except Exception:
            app.logger.exception("Falha ao enviar notificação WhatsApp para %s", digits)
