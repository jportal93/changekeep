"""Unit tests of the key tool. Run with: python -m unittest discover keys"""
import base64
import hashlib
import hmac
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import changekeep_keys as keys  # noqa: E402

KEY = bytes(range(32))


def seal(key, plain):
    """What the connector does, written again here so the format is pinned by a second implementation."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    random = os.urandom(24)
    value_key = hmac.new(key, b"changekeep-v1" + random[:12], hashlib.sha256).digest()
    return base64.urlsafe_b64encode(random + AESGCM(value_key).encrypt(random[12:], plain, None)).decode().rstrip("=")


def kid(key):
    return hashlib.sha256(b"changekeep-key-id" + key).hexdigest()[:8]


def text(key):
    return base64.b64encode(key).decode()


RING = keys.Ring(text(KEY), "")


class FakeStore:
    def __init__(self):
        self.rows = {}

    def wrapped_key(self, key_id):
        return self.rows.get(key_id)


class Values(unittest.TestCase):
    def test_source_key(self):
        self.assertEqual(keys.decrypt(f"ck1.{kid(KEY)}." + seal(KEY, "Calle 1 ñ".encode()), RING), "Calle 1 ñ")

    def test_person_key(self):
        store, person = FakeStore(), os.urandom(32)
        store.rows["ab" * 16] = f"{kid(KEY)}." + seal(KEY, person)
        value = f"ck2.{'ab' * 16}." + seal(person, b"asthma")
        self.assertEqual(keys.decrypt(value, RING, store), "asthma")
        store.rows["ab" * 16] = None
        self.assertIsNone(keys.decrypt(value, RING, store))

    def test_wrong_key_and_changed_value(self):
        value = f"ck1.{kid(KEY)}." + seal(KEY, b"x")
        with self.assertRaises(ValueError):
            keys.decrypt(value, keys.Ring(text(bytes(32)), ""))
        with self.assertRaises(ValueError):
            keys.decrypt(value[:-3] + ("AAA" if not value.endswith("AAA") else "BBB"), RING)
        for other in ("hello", "ck1.x", "ck3.a.b", "**********", "ck1." + seal(KEY, b"x")):
            with self.assertRaises(ValueError):
                keys.decrypt(other, RING)

    def test_person_value_needs_the_store(self):
        with self.assertRaises(ValueError):
            keys.decrypt("ck2." + "ab" * 16 + ".AAAA", RING)

    def test_subject_is_not_stored_in_clear(self):
        self.assertEqual(keys.subject_id("crm", 7), hashlib.sha256(b"crm:7").hexdigest())

    def test_rotation(self):
        new = bytes(range(32, 64))
        ring = keys.Ring(text(new), f" {text(KEY)} ,")
        self.assertEqual(ring.current_id, kid(new))
        old_value = f"ck1.{kid(KEY)}." + seal(KEY, b"before")
        new_value = f"ck1.{kid(new)}." + keys.seal(new, b"after")
        self.assertEqual((keys.decrypt(old_value, ring), keys.decrypt(new_value, ring)), ("before", "after"))
        with self.assertRaises(ValueError) as error:
            keys.decrypt(old_value, keys.Ring(text(new), ""))
        self.assertIn(kid(KEY), str(error.exception))
        person = os.urandom(32)
        self.assertEqual(ring.open_wrapped(f"{kid(KEY)}." + seal(KEY, person)), person)
        self.assertEqual(ring.open_wrapped(f"{kid(new)}." + keys.seal(new, person)), person)


if __name__ == "__main__":
    unittest.main()
