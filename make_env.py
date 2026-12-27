"""Create .env, or rotate the session key and admin password in it. Secrets are never printed.

    python make_env.py            asks for everything it needs
"""
import getpass
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import quote

from dotenv import dotenv_values
from werkzeug.security import generate_password_hash

ENV = Path(__file__).resolve().parent / '.env'
MIN_LENGTH = 12


def ask_password(label):
    first = getpass.getpass(f'{label}: ')
    if len(first) < MIN_LENGTH:
        sys.exit(f'Use at least {MIN_LENGTH} characters.')
    if first != getpass.getpass('Repeat it: '):
        sys.exit('The two entries differ. Nothing was changed.')
    return first


def main():
    values = {'FLASK_APP': 'app.py', 'FLASK_RUN_PORT': '5000', 'SESSION_COOKIE_SECURE': '1'}
    if ENV.exists():
        values.update({k: v for k, v in dotenv_values(ENV, interpolate=False).items() if v is not None})
    values.pop('ADMIN_PASSWORD', None)

    name = input(f"Admin username [{values.get('ADMIN_USERNAME', 'admin')}]: ").strip()
    values['ADMIN_USERNAME'] = name or values.get('ADMIN_USERNAME', 'admin')
    values['ADMIN_PASSWORD_HASH'] = generate_password_hash(ask_password('New admin password'))
    values['FLASK_SECRET'] = secrets.token_urlsafe(48)

    if input('Change the database login too? [y/N]: ').strip().lower() == 'y':
        user = input('Database user: ').strip()
        password = getpass.getpass('Database password: ')
        host = input('Host [localhost]: ').strip() or 'localhost'
        db = input('Database [student_db]: ').strip() or 'student_db'
        values['DATABASE_URL'] = f"mysql+pymysql://{quote(user, safe='')}:{quote(password, safe='')}@{host}/{db}"
    elif not values.get('DATABASE_URL'):
        sys.exit('There is no database login yet, so answer y to that question.')
    if input('Is this your own computer, without HTTPS? [y/N]: ').strip().lower() == 'y':
        values['SESSION_COOKIE_SECURE'] = '0'
    else:
        values['SESSION_COOKIE_SECURE'] = '1'

    # Owner-only file, replaced in one step
    draft = ENV.with_name('.env.new')
    fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        for key, value in values.items():
            f.write("{}='{}'\n".format(key, value.replace('\\', '\\\\').replace("'", "\\'")))
    os.replace(draft, ENV)
    print('Saved .env. Restart the app. Everyone will need to log in again.')


if __name__ == '__main__':
    main()
