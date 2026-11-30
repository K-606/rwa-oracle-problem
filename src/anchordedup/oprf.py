"""Oblivious PRF tagging on top of libsodium's ristretto255 group.

No cryptographic primitive is implemented here.  Group encoding, hash-to-group,
scalar arithmetic and scalar multiplication are all calls into libsodium
(https://libsodium.org, ISC licence), loaded with ``ctypes``.  The protocol is
the blind-evaluation pattern given in libsodium's ristretto255 documentation
(2HashDH, Jarecki and Liu, TCC 2009):

    client:  r <- random scalar,  B = r * H1(x)                --> server
    server:  check B is a valid point,  E = k * B              --> client
    client:  Y = (1/r) * E = k * H1(x),   tag = H2(x, Y)

Multi-server variant: the key is additively shared, k = k_1 + ... + k_n, the
client sends the same B to every operator and adds the answers, so no single
operator can evaluate the PRF on its own.

This is NOT a conforming RFC 9497 implementation (the hash-to-group domain
separation and the finalisation hash differ).  A deployment should use a
maintained RFC 9497 library such as the ``voprf`` Rust crate or Cloudflare's
CIRCL; the experiments only need *a* secure OPRF.

libsodium location: found automatically on Linux/macOS/Windows; override with
the environment variable ANCHORDEDUP_LIBSODIUM=/path/to/libsodium.{so,dylib,dll}.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import hmac
import os
import secrets
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

POINT_BYTES = 32
SCALAR_BYTES = 32
HASH_BYTES = 64
ELEMENT_BYTES = POINT_BYTES  # bytes on the wire per group element

_DST_H1 = b"anchordedup-v2-H1-ristretto255-SHA512"
_DST_H2 = b"anchordedup-v2-H2"


def _load_libsodium() -> ctypes.CDLL:
    candidates = [
        os.environ.get("ANCHORDEDUP_LIBSODIUM"),
        ctypes.util.find_library("sodium"),
        ctypes.util.find_library("libsodium"),
        "libsodium.so.26", "libsodium.so.23", "libsodium.so",
        "/opt/homebrew/lib/libsodium.dylib", "/usr/local/lib/libsodium.dylib", "libsodium.dylib",
        "libsodium.dll",
    ]
    errors = []
    for c in candidates:
        if not c:
            continue
        try:
            lib = ctypes.CDLL(c)
            if lib.sodium_init() < 0:
                raise OSError("sodium_init failed")
            return lib
        except OSError as e:  # try the next candidate
            errors.append(f"{c}: {e}")
    raise ImportError(
        "libsodium (>= 1.0.18) not found. Install it (apt-get install libsodium23 | "
        "brew install libsodium) or set ANCHORDEDUP_LIBSODIUM. Tried: " + "; ".join(errors)
    )


_sodium = _load_libsodium()
_sodium.sodium_version_string.restype = ctypes.c_char_p
LIBSODIUM_VERSION = _sodium.sodium_version_string().decode()

_buf = ctypes.create_string_buffer


def _from_hash(h64: bytes) -> bytes:
    out = _buf(POINT_BYTES)
    if _sodium.crypto_core_ristretto255_from_hash(out, h64) != 0:
        raise ValueError("from_hash failed")
    return out.raw


def _is_valid_point(p: bytes) -> bool:
    return len(p) == POINT_BYTES and _sodium.crypto_core_ristretto255_is_valid_point(p) == 1


def _scalarmult(n: bytes, p: bytes) -> bytes:
    out = _buf(POINT_BYTES)
    if _sodium.crypto_scalarmult_ristretto255(out, n, p) != 0:
        raise ValueError("scalar multiplication produced the identity element")
    return out.raw


def _point_add(p: bytes, q: bytes) -> bytes:
    out = _buf(POINT_BYTES)
    if _sodium.crypto_core_ristretto255_add(out, p, q) != 0:
        raise ValueError("invalid point in addition")
    return out.raw


def random_scalar() -> bytes:
    out = _buf(SCALAR_BYTES)
    _sodium.crypto_core_ristretto255_scalar_random(out)
    return out.raw


def _scalar_invert(s: bytes) -> bytes:
    out = _buf(SCALAR_BYTES)
    if _sodium.crypto_core_ristretto255_scalar_invert(out, s) != 0:
        raise ValueError("scalar is zero")
    return out.raw


def scalar_add(a: bytes, b: bytes) -> bytes:
    out = _buf(SCALAR_BYTES)
    _sodium.crypto_core_ristretto255_scalar_add(out, a, b)
    return out.raw


def hash_to_group(x: bytes) -> bytes:
    """H1: 64 uniform bytes from SHA-512, mapped to the group by libsodium."""
    return _from_hash(hashlib.sha512(_DST_H1 + x).digest())


def finalize_hash(x: bytes, y: bytes) -> bytes:
    """H2: 32-byte tag from the input and the unblinded group element."""
    return hashlib.sha256(_DST_H2 + len(x).to_bytes(4, "big") + x + y).digest()


# ---------------------------------------------------------------- server side

@dataclass
class OPRFServer:
    key: bytes = field(default_factory=random_scalar)
    evaluations: int = 0

    def evaluate(self, blinded: bytes) -> bytes:
        if not _is_valid_point(blinded):
            raise ValueError("blinded element is not a valid ristretto255 point")
        self.evaluations += 1
        return _scalarmult(self.key, blinded)

    def direct(self, x: bytes) -> bytes:
        """Non-oblivious evaluation; used only in tests to check correctness."""
        return finalize_hash(x, _scalarmult(self.key, hash_to_group(x)))


# ---------------------------------------------------------------- client side

def blind(x: bytes) -> Tuple[bytes, bytes]:
    r = random_scalar()
    return r, _scalarmult(r, hash_to_group(x))


def unblind(x: bytes, r: bytes, evaluated: bytes) -> bytes:
    if not _is_valid_point(evaluated):
        raise ValueError("server response is not a valid ristretto255 point")
    return finalize_hash(x, _scalarmult(_scalar_invert(r), evaluated))


@dataclass
class MultiServerOPRF:
    """n-of-n additively shared key across independent registry operators."""

    servers: List[OPRFServer]

    @classmethod
    def create(cls, n: int) -> "MultiServerOPRF":
        return cls([OPRFServer() for _ in range(n)])

    def joint_key(self) -> bytes:  # test helper only; no party knows this in deployment
        k = self.servers[0].key
        for s in self.servers[1:]:
            k = scalar_add(k, s.key)
        return k

    def evaluate_obliviously(self, inputs: Sequence[bytes]) -> List[bytes]:
        tags = []
        for x in inputs:
            r, b = blind(x)
            e = self.servers[0].evaluate(b)
            for s in self.servers[1:]:
                e = _point_add(e, s.evaluate(b))
            tags.append(unblind(x, r, e))
        return tags


# ---------------------------------------------------------------- fast PRF

@dataclass
class HmacPRF:
    """Keyed PRF (Python standard library HMAC-SHA256) with the same interface,
    used to run large experiments quickly.

    Duplicate detection depends only on whether two inputs are equal, and any
    PRF preserves equality, so detection results are identical to the OPRF;
    ``tests/test_oprf.py`` checks this on a sample.
    """

    key: bytes = field(default_factory=lambda: secrets.token_bytes(32))

    def evaluate_obliviously(self, inputs: Sequence[bytes]) -> List[bytes]:
        return [hmac.new(self.key, x, hashlib.sha256).digest() for x in inputs]
