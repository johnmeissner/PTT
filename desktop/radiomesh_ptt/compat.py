"""Runtime shims, imported before pymumble.

* protobuf 3.12 (pinned by pymumble 1.6.1) only works in pure-Python mode on current Python.
* opuslib finds libopus with ctypes.util.find_library("opus"); on Windows the build ships
  opus.dll next to the program, so that folder goes on the DLL search path first.
* pymumble calls ssl.wrap_socket(), removed in Python 3.12. The replacement verifies the
  server's certificate (system trust store + host name) and, for servers the user chose to
  trust, pins the certificate's SHA-256 fingerprint instead.
"""
from __future__ import annotations

import hashlib
import os
import socket
import ssl
import sys

os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")


def _bundle_dir() -> str:
    return getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(sys.argv[0] or __file__)))


if sys.platform == "win32":
    for d in (_bundle_dir(), os.path.dirname(os.path.abspath(__file__))):
        if os.path.exists(os.path.join(d, "opus.dll")):
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            try:
                os.add_dll_directory(d)
            except (AttributeError, OSError):
                pass
            import ctypes.util

            _orig_find = ctypes.util.find_library

            def _find_library(name, _d=d, _orig=_orig_find):
                if name == "opus":
                    return os.path.join(_d, "opus.dll")
                return _orig(name)

            ctypes.util.find_library = _find_library
            break


class TlsPolicy:
    """Settings for the next connection (pymumble passes the shim nothing but the socket)."""

    host: str = ""
    pinned: set = set()  # SHA-256 fingerprints (lower-case hex) the user chose to trust


def fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def pretty_fingerprint(fp: str) -> str:
    return ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)).upper()


class _PinnedSocket(ssl.SSLSocket):
    """Accepts only a certificate whose fingerprint the user trusted (checked after the handshake)."""

    def connect(self, addr):  # noqa: D401
        super().connect(addr)
        fp = fingerprint(self.getpeercert(binary_form=True) or b"")
        if fp not in TlsPolicy.pinned:
            self.close()
            raise ssl.SSLError("server certificate does not match the trusted one")


def _context(verify: bool, pinned: bool, certfile=None, keyfile=None) -> ssl.SSLContext:
    if verify:
        ctx = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)  # Windows: system cert store
    else:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    if pinned:
        ctx.sslsocket_class = _PinnedSocket
    if certfile:
        ctx.load_cert_chain(certfile, keyfile)
    return ctx


def _wrap_socket(sock, keyfile=None, certfile=None, ssl_version=None, **_kw):
    # pymumble wraps before connecting: the handshake (and any verification error) happens in
    # connect(), which pymumble reports as a failed connection.
    pinned = bool(TlsPolicy.pinned)
    ctx = _context(verify=not pinned, pinned=pinned, certfile=certfile, keyfile=keyfile)
    return ctx.wrap_socket(sock, server_hostname=TlsPolicy.host or None)


class CertProblem:
    """Why a server's certificate isn't accepted, for the trust prompt."""

    def __init__(self, host, port, fp, subject, issuer, not_after, reason):
        self.host, self.port, self.fingerprint = host, port, fp
        self.subject, self.issuer, self.not_after, self.reason = subject, issuer, not_after, reason


def diagnose_certificate(host: str, port: int, pinned: set) -> "CertProblem | None":
    """After a failed connect: is the server's certificate the reason? None = it's fine (or unreachable)."""
    try:
        with socket.create_connection((host, port), timeout=8) as raw:
            with _context(False, False).wrap_socket(raw, server_hostname=host) as s:
                der = s.getpeercert(binary_form=True) or b""
    except OSError:
        return None
    fp = fingerprint(der)
    if fp in pinned:
        return None
    reason = ""
    try:
        with socket.create_connection((host, port), timeout=8) as raw:
            with _context(True, False).wrap_socket(raw, server_hostname=host):
                return None  # verifies fine: the problem is something else
    except ssl.SSLCertVerificationError as e:
        reason = e.verify_message or str(e)
    except OSError:
        return None
    subject = issuer = not_after = ""
    try:
        from cryptography import x509

        c = x509.load_der_x509_certificate(der)
        subject, issuer = c.subject.rfc4514_string(), c.issuer.rfc4514_string()
        not_after = str(getattr(c, "not_valid_after_utc", None) or c.not_valid_after)
    except Exception:
        pass
    if pinned:
        reason = "the certificate changed since you trusted it"
    return CertProblem(host, port, fp, subject, issuer, not_after, reason)


ssl.wrap_socket = _wrap_socket  # type: ignore[attr-defined]
if not hasattr(ssl, "PROTOCOL_TLSv1"):
    ssl.PROTOCOL_TLSv1 = ssl.PROTOCOL_TLS  # type: ignore[attr-defined]
