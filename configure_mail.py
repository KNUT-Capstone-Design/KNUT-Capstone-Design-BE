"""Local Gmail configuration helper. Never included with credentials in a ZIP."""
import json
import re
from getpass import getpass
from pathlib import Path


def main():
    print('Gmail 발송 계정을 설정합니다. 받는 이메일은 Gmail·네이버 등 모두 가능합니다.')
    print('Google 계정에서 2단계 인증을 켜고 앱 비밀번호를 먼저 만드세요.')
    print('일반 Google 로그인 비밀번호를 입력하지 마세요.')
    username = input('발송용 이메일: ').strip()
    if not re.fullmatch(r'[^@\s<>;,]+@[^@\s<>;,]+\.[^@\s<>;,]+', username):
        raise ValueError('이메일 주소를 확인해 주세요.')
    password = getpass('Google 앱 비밀번호 (입력 내용은 표시되지 않음): ').replace(' ', '')
    if len(password) != 16:
        raise ValueError('Google 앱 비밀번호 16자리를 입력해 주세요.')
    destination = Path(__file__).resolve().parent / 'mail-settings.local.json'
    settings = {'host': 'smtp.gmail.com', 'port': 465, 'security': 'ssl', 'username': username, 'password': password}
    destination.write_text(json.dumps(settings, indent=2), encoding='utf-8')
    print('메일 설정을 저장했습니다. 회원가입 화면에서 실제 인증메일 수신을 확인해 주세요.')
    print('mail-settings.local.json에는 비밀정보가 있습니다. GitHub나 공유 ZIP에 넣지 마세요.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, KeyboardInterrupt, EOFError) as error:
        print('메일 설정을 완료하지 못했습니다.' if not isinstance(error, ValueError) else str(error))
        raise SystemExit(1)
