"""SMTP settings stay local; codes and credentials are never logged."""
import json
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path


class MailUnavailable(Exception):
    pass


def send_verification_code(recipient: str, code: str):
    settings_path = Path(__file__).resolve().parents[1] / 'mail-settings.local.json'
    try:
        settings = json.loads(settings_path.read_text(encoding='utf-8-sig')) if settings_path.exists() else {}
        host = os.getenv('CAPSTONE_SMTP_HOST', settings.get('host', 'smtp.gmail.com'))
        port = int(os.getenv('CAPSTONE_SMTP_PORT', str(settings.get('port', 465))))
        username = os.getenv('CAPSTONE_SMTP_USERNAME', settings.get('username', '')).strip()
        password = os.getenv('CAPSTONE_SMTP_PASSWORD', settings.get('password', '')).replace(' ', '')
        security = os.getenv('CAPSTONE_SMTP_SECURITY', settings.get('security', 'ssl'))
        if not host or not username or not password or security not in ('ssl', 'starttls'):
            raise MailUnavailable()
        message = EmailMessage()
        message['Subject'] = '[안심링크] 회원가입 이메일 인증번호'
        message['From'] = username
        message['To'] = recipient
        message.set_content(f'안심링크 회원가입 인증번호는 {code} 입니다.\n\n10분 이내에 입력해 주세요.\n직접 요청하지 않았다면 이 메일을 무시해 주세요.')
        context = ssl.create_default_context()
        smtp_class = smtplib.SMTP_SSL if security == 'ssl' else smtplib.SMTP
        kwargs = {'timeout': 8}
        if security == 'ssl':
            kwargs['context'] = context
        with smtp_class(host, port, **kwargs) as smtp:
            if security == 'starttls':
                smtp.ehlo()
                smtp.starttls(context=context)
                smtp.ehlo()
            smtp.login(username, password)
            smtp.send_message(message)
    except (OSError, ValueError, TypeError, AttributeError, MailUnavailable):
        # SMTP exceptions inherit OSError. Never expose server replies or secrets.
        raise MailUnavailable('인증메일을 보내지 못했습니다. 발송 계정 설정과 네트워크를 확인해 주세요.') from None
