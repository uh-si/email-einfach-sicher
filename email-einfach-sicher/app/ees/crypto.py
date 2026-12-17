"""Kryptografie.

* Passwort -> Schlüssel: Argon2id (64 MiB, 3 Iterationen)
* Daten: AES-256-GCM. Dateien werden in 1-MiB-Blöcken verschlüsselt
  (STREAM-Konstruktion: Nonce = Präfix | Blockzähler | Letzter-Block-Flag),
  so dass auch sehr große Dateien mit wenig Speicher ver- und entschlüsselt werden.
* Upload-Anfragen mit Passwort: X25519-Schlüsselpaar. Externe Uploads werden mit dem
  öffentlichen Schlüssel versiegelt, der private Schlüssel liegt nur passwortgeschützt vor.
"""
import base64
import hashlib
import os
import threading
from pathlib import Path
from typing import Iterator

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import serialization

MAGIC = b"CMF1"
CHUNK = 1024 * 1024
TAG = 16
PREFIX = 7

__all__ = ["InvalidTag"]


# Jede Argon2-Berechnung belegt 64 MiB. Begrenzt, damit viele gleichzeitige Passwortversuche
# den Arbeitsspeicher des Servers nicht füllen können.
ARGON2_SLOTS = threading.BoundedSemaphore(4)


def derive_kek(password: str, salt: bytes) -> bytes:
    if not salt:
        raise ValueError("Kein Schlüsselmaterial vorhanden")
    with ARGON2_SLOTS:
        return hash_secret_raw(password.encode("utf-8"), salt, time_cost=3, memory_cost=65536,
                               parallelism=2, hash_len=32, type=Type.ID)


def new_key() -> bytes:
    return os.urandom(32)


def new_salt() -> bytes:
    return os.urandom(16)


def encrypt_bytes(key: bytes, data: bytes, aad: bytes = b"") -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(key).encrypt(nonce, data, aad)


def decrypt_bytes(key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad)


def wrap_key(kek: bytes, dek: bytes) -> bytes:
    return encrypt_bytes(kek, dek, b"cm-wrap")


def unwrap_key(kek: bytes, blob: bytes) -> bytes:
    """Wirft InvalidTag bei falschem Passwort."""
    return decrypt_bytes(kek, blob, b"cm-wrap")


def protect_new_key(password: str) -> tuple[bytes, bytes, bytes]:
    """Erzeugt einen Datenschlüssel und schützt ihn mit dem Passwort -> (dek, salt, wrapped)."""
    dek, salt = new_key(), new_salt()
    return dek, salt, wrap_key(derive_kek(password, salt), dek)


def unlock_key(password: str, salt: bytes, wrapped: bytes) -> bytes:
    return unwrap_key(derive_kek(password, salt), wrapped)


# ---------------------------------------------------------------- Dateien (Streaming)

def _nonce(prefix: bytes, counter: int, last: bool) -> bytes:
    return prefix + counter.to_bytes(4, "big") + (b"\x01" if last else b"\x00")


def encrypted_size(plain_size: int) -> int:
    chunks = max(1, -(-plain_size // CHUNK))
    return len(MAGIC) + PREFIX + plain_size + chunks * TAG


def encrypt_file(key: bytes, src: Path, dst: Path) -> None:
    aes = AESGCM(key)
    prefix = os.urandom(PREFIX)
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        fout.write(MAGIC + prefix)
        counter = 0
        cur = fin.read(CHUNK)
        while True:
            nxt = fin.read(CHUNK)
            last = not nxt
            fout.write(aes.encrypt(_nonce(prefix, counter, last), cur, None))
            if last:
                break
            counter += 1
            cur = nxt


def header_len() -> int:
    return len(MAGIC) + PREFIX


def block_count(plain_size: int) -> int:
    return max(1, -(-plain_size // CHUNK))


def cipher_offset(plain_offset: int) -> int:
    """Position in der verschlüsselten Datei für einen Klartext-Offset (Vielfaches von CHUNK)."""
    return header_len() + plain_offset + (plain_offset // CHUNK) * TAG


def new_file_header() -> tuple[bytes, bytes]:
    prefix = os.urandom(PREFIX)
    return MAGIC + prefix, prefix


def encrypt_block(key: bytes, prefix: bytes, counter: int, last: bool, data: bytes) -> bytes:
    return AESGCM(key).encrypt(_nonce(prefix, counter, last), data, None)


def decrypt_range(key: bytes, path: Path, plain_size: int, start: int = 0, end: int | None = None,
                  ) -> Iterator[bytes]:
    """Entschlüsselt die Bytes start..end (inklusive) einer Datei im Blockformat."""
    if end is None or end >= plain_size:
        end = plain_size - 1
    aes = AESGCM(key)
    n = block_count(plain_size)
    with open(path, "rb") as f:
        head = f.read(header_len())
        if head[:4] != MAGIC:
            raise ValueError("Unbekanntes Dateiformat")
        prefix = head[4:]
        if plain_size == 0:
            aes.decrypt(_nonce(prefix, 0, True), f.read(TAG), None)
            return
        first = start // CHUNK
        f.seek(cipher_offset(first * CHUNK))
        for i in range(first, n):
            block_start = i * CHUNK
            if block_start > end:
                return
            length = min(CHUNK, plain_size - block_start)
            data = aes.decrypt(_nonce(prefix, i, i == n - 1), f.read(length + TAG), None)
            lo = max(start - block_start, 0)
            hi = min(end - block_start + 1, length)
            yield data[lo:hi]


def decrypt_iter(key: bytes, path: Path) -> Iterator[bytes]:
    aes = AESGCM(key)
    with open(path, "rb") as f:
        head = f.read(len(MAGIC) + PREFIX)
        if head[:4] != MAGIC:
            raise ValueError("Unbekanntes Dateiformat")
        prefix = head[4:]
        counter = 0
        cur = f.read(CHUNK + TAG)
        while True:
            nxt = f.read(CHUNK + TAG)
            last = not nxt
            yield aes.decrypt(_nonce(prefix, counter, last), cur, None)
            if last:
                return
            counter += 1
            cur = nxt


# ---------------------------------------------------------------- Versiegeln (X25519)

def new_keypair(password: str) -> tuple[bytes, bytes, bytes]:
    """-> (public_key, salt, wrapped_private_key)"""
    priv = X25519PrivateKey.generate()
    raw_priv = priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                  serialization.NoEncryption())
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    salt = new_salt()
    return pub, salt, wrap_key(derive_kek(password, salt), raw_priv)


def _seal_kek(shared: bytes, eph_pub: bytes, pub: bytes) -> bytes:
    return HKDF(hashes.SHA256(), 32, None, b"cm-seal" + eph_pub + pub).derive(shared)


def seal_key(pub: bytes, dek: bytes) -> bytes:
    eph = X25519PrivateKey.generate()
    eph_pub = eph.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    shared = eph.exchange(X25519PublicKey.from_public_bytes(pub))
    return eph_pub + wrap_key(_seal_kek(shared, eph_pub, pub), dek)


def unseal_key(password: str, salt: bytes, wrapped_priv: bytes, pub: bytes, sealed: bytes) -> bytes:
    raw_priv = unlock_key(password, salt, wrapped_priv)
    priv = X25519PrivateKey.from_private_bytes(raw_priv)
    eph_pub = sealed[:32]
    shared = priv.exchange(X25519PublicKey.from_public_bytes(eph_pub))
    return unwrap_key(_seal_kek(shared, eph_pub, pub), sealed[32:])


# ---------------------------------------------------------------- Server-Geheimnis

def server_subkey(secret: str, purpose: str) -> bytes:
    return HKDF(hashes.SHA256(), 32, None, b"cm-" + purpose.encode()).derive(secret.encode())


def seal_setting(secret: str, value: str) -> str:
    return "enc:" + base64.b64encode(encrypt_bytes(server_subkey(secret, "settings"), value.encode())).decode()


def open_setting(secret: str, value: str) -> str:
    if not value.startswith("enc:"):
        return value
    return decrypt_bytes(server_subkey(secret, "settings"), base64.b64decode(value[4:])).decode()


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()
