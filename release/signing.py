"""signing: the private side of the brain's Ed25519 signature (RFC 8032), for make_key.py and make_release.py only. The
apps have only the checking side (brain/agent_boot.py), whose curve arithmetic this uses: nothing else is installed."""
import hashlib, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "brain"))
import agent_boot as boot  # noqa: E402

SECRET = "BRAIN_SIGNING_KEY"        # the environment secret's name, and the variable the signing step gets it in


def halves(seed):
    if len(seed) != 32: raise ValueError("a private key has 32 bytes")
    h = bytearray(hashlib.sha512(seed).digest())
    h[0] &= 248; h[31] = h[31] & 127 | 64
    return int.from_bytes(h[:32], "little"), bytes(h[32:])


def public(seed): return boot.pack(boot.times(halves(seed)[0], boot.BASE))


def sign(seed, message):
    a, prefix = halves(seed)
    key = boot.pack(boot.times(a, boot.BASE))
    number = lambda *parts: int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little") % boot.L
    r = number(prefix, message)
    big_r = boot.pack(boot.times(r, boot.BASE))
    return big_r + ((r + number(big_r, key, message) * a) % boot.L).to_bytes(32, "little")
