import getpass, hashlib, secrets, os, re
from pathlib import Path
p = Path('.env')
if p.exists():
    raise SystemExit('.env already exists; refusing to overwrite')
user = input('Admin login: ').strip()
if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', user):
    raise SystemExit('Use 1–64 ASCII letters, digits, dots, underscores or hyphens')
password = getpass.getpass('Admin password (at least 12 chars): ')
if len(password) < 12 or len(password) > 256 or password != getpass.getpass('Repeat password: '):
    raise SystemExit('Password mismatch or invalid length')
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000)
fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as f:
    f.write(f'ADMIN_USER={user}\nADMIN_PASSWORD_HASH={salt.hex()}${digest.hex()}\nSESSION_SECRET={secrets.token_hex(32)}\nLINK_ENCRYPTION_KEY={secrets.token_hex(32)}\nPUBLIC_ORIGIN=https://go.ravshan.tv\nLINK_DB=/opt/ravshan-link/data/links.sqlite3\nCOOKIE_SECURE=1\n')
print('Created .env (0600); keep it private.')
