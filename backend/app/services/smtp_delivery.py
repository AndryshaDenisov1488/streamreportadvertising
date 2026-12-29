import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText


def send_html_sync(
    *,
    host: str,
    port: int,
    user: str,
    password: str,
    use_tls: bool,
    use_ssl: bool,
    from_addr: str,
    to_addr: str,
    subject: str,
    body_html: str,
) -> None:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.attach(MIMEText(body_html, "html", "utf-8"))
    transport = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with transport(host, port, timeout=5) as smtp:
        # Fail over quickly on connection errors, allow longer for delivery.
        smtp.sock.settimeout(30)
        if use_tls and not use_ssl:
            smtp.starttls()
        if user and password:
            smtp.login(user, password)
        smtp.send_message(msg, from_addr=from_addr, to_addrs=[to_addr])
