import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets


ROLES = ("manager", "warehouse", "buyer", "accountant", "director", "admin", "assistant")


def digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600_000).hex()


def initialize(path):
    users_path = Path(path)
    users = {}
    passwords = {}
    for role in ROLES:
        password = secrets.token_urlsafe(15)
        salt = secrets.token_hex(16)
        users[role] = {"role": role, "salt": salt, "digest": digest(password, salt)}
        passwords[role] = password
    fd = os.open(users_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as output:
        json.dump(users, output)
    return passwords


def authenticate(users, login, password):
    if len(password) > 160:
        return None
    record = users.get(login)
    salt = record["salt"] if record else "0" * 32
    expected = record["digest"] if record else "0" * 64
    return record if hmac.compare_digest(digest(password, salt), expected) else None


if __name__ == "__main__":
    import sys

    passwords = initialize(sys.argv[1])
    print("ТехноДом · учётные записи")
    for role, password in passwords.items():
        print(f"{role}\t{password}")
