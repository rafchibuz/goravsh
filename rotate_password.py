"""Rotate the administrator password without changing the database encryption key."""
import getpass
import hashlib
import os
from pathlib import Path
import secrets
import tempfile

p = Path('.env')
lines = p.read_text().splitlines()
required = {'LINK_ENCRYPTION_KEY', 'ADMIN_PASSWORD_HASH', 'SESSION_SECRET'}
if not required.issubset({line.partition('=')[0] for line in lines}):
    raise SystemExit('Missing required settings; refusing to edit .env')
password = getpass.getpass('New password (12–256 chars): ')
if not 12 <= len(password) <= 256 or password != getpass.getpass('Repeat: '):
    raise SystemExit('Password mismatch or invalid length')
salt = secrets.token_bytes(16)
digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 600_000)
updates = {'ADMIN_PASSWORD_HASH': salt.hex() + '$' + digest.hex(), 'SESSION_SECRET': secrets.token_hex(32)}
fd, name = tempfile.mkstemp(prefix='.env.', dir=p.parent)
try:
    with os.fdopen(fd, 'w') as f:
        for line in lines:
            key = line.partition('=')[0]
            f.write((key + '=' + updates[key] if key in updates else line) + '\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(name, p)
finally:
    if os.path.exists(name):
        os.unlink(name)
print('Password and session secret changed. Encryption key preserved. Restart service.')
