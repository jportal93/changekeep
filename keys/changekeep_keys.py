#!/usr/bin/env python3
"""Reads values that Changekeep encrypted, and destroys the key of a person.

    export CK_PII_KEY=...                      # the key of the source
    export CK_KEYSTORE_URL=jdbc:postgresql://keys.internal:5432/keys CK_KEYSTORE_USER=... CK_KEYSTORE_PASSWORD=...

    ./keys/changekeep_keys.py decrypt ck1.1a2b3c4d.AbC...   # or one value per line on standard input
    ./keys/changekeep_keys.py shred --scope crm --subject 4521
    ./keys/changekeep_keys.py status --scope crm --subject 4521
    ./keys/changekeep_keys.py key-id                        # the id of CK_PII_KEY, as written in the values
    ./keys/changekeep_keys.py rewrap                        # after rotating CK_PII_KEY: wrap every person's key with the new one

Earlier keys go in CK_PII_KEYS_OLD, separated by commas. The key store is only needed for values that start
with ck2, for shred and for rewrap. This tool takes the keys themselves: if yours are wrapped by a key management
service, open them with that service first.
"""
import argparse
import base64
import binascii
import hashlib
import hmac
import os
import re
import secrets
import sys

LABEL = b"changekeep-v1"
TABLE = "changekeep_keys"


def parse_key(text, name="CK_PII_KEY"):
    try:
        key = base64.b64decode(text.strip(), validate=True)
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        sys.exit(f"{name} must be 32 random bytes in base64, the same value the connector uses")
    return key


def key_id(key):
    """The id written in every value: which key wrote it, without revealing the key."""
    return hashlib.sha256(b"changekeep-key-id" + key).hexdigest()[:8]


class Ring:
    """The current key of the source and the earlier ones, by id."""

    def __init__(self, current=None, old=None):
        current = current if current is not None else os.environ.get("CK_PII_KEY", "")
        old = old if old is not None else os.environ.get("CK_PII_KEYS_OLD", "")
        self.current = parse_key(current)
        self.current_id = key_id(self.current)
        self.keys = {self.current_id: self.current}
        for item in old.split(","):
            if item.strip():
                key = parse_key(item, "CK_PII_KEYS_OLD")
                self.keys[key_id(key)] = key

    def key(self, wanted):
        if wanted not in self.keys:
            raise ValueError(f"written with key {wanted}, which is not in CK_PII_KEY or CK_PII_KEYS_OLD")
        return self.keys[wanted]

    def open_wrapped(self, wrapped):
        wanted, _, data = wrapped.partition(".")
        return open_data(self.key(wanted), data)


def seal(key, plain):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    random = os.urandom(24)
    value_key = hmac.new(key, LABEL + random[:12], hashlib.sha256).digest()
    return base64.urlsafe_b64encode(random + AESGCM(value_key).encrypt(random[12:], plain, None)).decode().rstrip("=")


def open_data(key, data):
    """Opens the <data> part of a value. Raises ValueError if the key is wrong or the value was changed."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError) as error:
        raise ValueError("not a Changekeep value") from error
    if len(raw) < 40:
        raise ValueError("not a Changekeep value")
    value_key = hmac.new(key, LABEL + raw[:12], hashlib.sha256).digest()
    try:
        return AESGCM(value_key).decrypt(raw[12:24], raw[24:], None)
    except InvalidTag as error:
        raise ValueError("the value cannot be opened with this key") from error


def subject_id(scope, subject):
    """How a person is named in the key store: never in clear."""
    return hashlib.sha256(f"{scope}:{subject}".encode()).hexdigest()


class Store:
    """The table of keys, in PostgreSQL or MySQL."""

    def __init__(self, url=None, user=None, password=None, table=TABLE):
        url = url or os.environ.get("CK_KEYSTORE_URL", "")
        match = re.fullmatch(r"jdbc:(postgresql|mysql)://([^:/?]+)(?::(\d+))?/([^?]+)(?:\?.*)?", url)
        if not match:
            sys.exit("CK_KEYSTORE_URL must look like jdbc:postgresql://host:5432/database or jdbc:mysql://host:3306/database")
        if not re.fullmatch(r"[A-Za-z0-9_.]+", table):
            sys.exit("the table name can only have letters, digits, _ and .")
        kind, host, port, database = match.groups()
        user = user or os.environ.get("CK_KEYSTORE_USER")
        password = password or os.environ.get("CK_KEYSTORE_PASSWORD")
        if kind == "postgresql":
            import pg8000.dbapi
            self.connection = pg8000.dbapi.connect(host=host, port=int(port or 5432), user=user, password=password, database=database)
        else:
            import pymysql
            self.connection = pymysql.connect(host=host, port=int(port or 3306), user=user, password=password, database=database)
        self.table = table

    def run(self, sql, *values):
        cursor = self.connection.cursor()
        cursor.execute(sql.format(table=self.table), values)
        rows = cursor.fetchall() if cursor.description else []
        count = cursor.rowcount
        self.connection.commit()
        return rows, count

    def wrapped_key(self, key_id):
        """The wrapped key with this id, or None if it is unknown or was destroyed."""
        rows, _ = self.run("SELECT wrapped_key FROM {table} WHERE key_id = %s", key_id)
        return rows[0][0] if rows else None

    def status(self, subject):
        rows, _ = self.run("SELECT key_id, wrapped_key IS NULL, created_at, shredded_at FROM {table} WHERE subject = %s", subject)
        return rows[0] if rows else None

    def shred(self, subject):
        """Destroys the key of a person. A person without a key gets a mark, so that none is ever created."""
        _, count = self.run("UPDATE {table} SET wrapped_key = NULL, shredded_at = CURRENT_TIMESTAMP WHERE subject = %s AND wrapped_key IS NOT NULL", subject)
        if count:
            return "destroyed"
        if self.status(subject):
            return "already destroyed"
        self.run("INSERT INTO {table} (subject, key_id, wrapped_key, created_at, shredded_at) VALUES (%s, %s, NULL, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
                 subject, secrets.token_hex(16))
        return "marked"

    def rewrap(self, ring):
        """Wraps every person's key with the current key of the source. Returns (changed, already current)."""
        rows, _ = self.run("SELECT subject, wrapped_key FROM {table} WHERE wrapped_key IS NOT NULL")
        changed = current = 0
        for subject, wrapped in rows:
            if wrapped.startswith(ring.current_id + "."):
                current += 1
                continue
            fresh = ring.current_id + "." + seal(ring.current, ring.open_wrapped(wrapped))
            _, count = self.run("UPDATE {table} SET wrapped_key = %s WHERE subject = %s AND wrapped_key = %s", fresh, subject, wrapped)
            changed += count
        return changed, current

    def close(self):
        self.connection.close()


def decrypt(value, ring, store=None):
    """The clear text of one value. None when its key was destroyed. Raises ValueError for anything that cannot be read."""
    parts = value.strip().split(".")
    if len(parts) != 3 or parts[0] not in ("ck1", "ck2"):
        raise ValueError("not a Changekeep value")
    if parts[0] == "ck1":
        return open_data(ring.key(parts[1]), parts[2]).decode()
    if store is None:
        raise ValueError("this value has the key of a person: the key store is needed")
    wrapped = store.wrapped_key(parts[1])
    if wrapped is None:
        return None
    return open_data(ring.open_wrapped(wrapped), parts[2]).decode()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    reader = commands.add_parser("decrypt", help="print the clear text of each value")
    reader.add_argument("values", nargs="*", help="values to read. Default: one per line on standard input")
    for name, text in (("shred", "destroy the key of a person"), ("status", "say whether a person has a key")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--scope", required=True, help="the source name, or piiScope if the source sets one")
        command.add_argument("--subject", required=True, help="the value that identifies the person, as it is in the database")
    commands.add_parser("key-id", help="print the id of CK_PII_KEY")
    commands.add_parser("rewrap", help="wrap every person's key with CK_PII_KEY, after a rotation")
    parser.add_argument("--table", default=TABLE, help="table of the key store")
    args = parser.parse_args(argv)

    if args.command == "key-id":
        print(Ring().current_id)
        return 0
    if args.command == "rewrap":
        ring, store = Ring(), Store(table=args.table)
        try:
            changed, current = store.rewrap(ring)
        except ValueError as error:
            sys.exit(f"Stopped: a key in the store was {error}")
        print(f"{changed} keys wrapped with key {ring.current_id}, {current} already were.")
        store.close()
        return 0
    if args.command == "decrypt":
        key = Ring()
        values = args.values or [line.strip() for line in sys.stdin if line.strip()]
        store = Store(table=args.table) if any(v.startswith("ck2.") for v in values) else None
        failed = False
        for value in values:
            try:
                text = decrypt(value, key, store)
                print("(key destroyed)" if text is None else text)
            except ValueError as error:
                failed = True
                print(f"(unreadable: {error})")
        return 1 if failed else 0

    store = Store(table=args.table)
    subject = subject_id(args.scope, args.subject)
    if args.command == "shred":
        result = store.shred(subject)
        print({"destroyed": "Key destroyed. Values encrypted for this person can no longer be read.",
               "already destroyed": "The key of this person was already destroyed.",
               "marked": "This person had no key. A mark was saved so that none is created."}[result])
    else:
        row = store.status(subject)
        if not row:
            print("No key: nothing was encrypted for this person yet.")
        elif row[1]:
            print(f"Key destroyed on {row[3]}.")
        else:
            print(f"Key {row[0].strip()} created on {row[2]}.")
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
