"""Checks that a request really comes from Alexa, for your skill, and is fresh.

Follows Amazon's rules for skills hosted outside AWS Lambda: certificate URL on s3.amazonaws.com/echo.api/,
certificate chain valid for echo-api.amazon.com, SHA-256 signature over the raw body, timestamp within 150 s.
"""
import base64
import os
import ssl
import time
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlparse

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.x509 import DNSName
from cryptography.x509.verification import PolicyBuilder, Store

_certs: dict[str, tuple] = {}
_roots = None


def _trust_store():
    global _roots
    if _roots is None:
        ders = ssl.create_default_context().get_ca_certs(binary_form=True)
        _roots = Store([x509.load_der_x509_certificate(d) for d in ders])
    return _roots


def application_id(req):
    return ((req.get("context") or {}).get("System", {}).get("application", {}).get("applicationId")
            or (req.get("session") or {}).get("application", {}).get("applicationId"))


def verify(headers, body: bytes, req: dict, skill_ids, check_signature=True):
    ts = req.get("request", {}).get("timestamp", "")
    t = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if abs((datetime.now(timezone.utc) - t).total_seconds()) > 150:
        raise ValueError("stale timestamp")
    app = application_id(req)
    if app not in skill_ids:
        raise ValueError(f"unknown skill: {app}")
    if not check_signature:
        return
    url = headers.get("SignatureCertChainUrl", "")
    u = urlparse(url)
    p = os.path.normpath(u.path).replace("\\", "/")
    if (u.scheme.lower() != "https" or (u.hostname or "").lower() != "s3.amazonaws.com"
            or not p.startswith("/echo.api/") or u.port not in (None, 443)):
        raise ValueError("bad certificate url")
    cached = _certs.get(url)
    if not cached or cached[1] < time.time():
        certs = x509.load_pem_x509_certificates(urllib.request.urlopen(url, timeout=3).read())
        verifier = PolicyBuilder().store(_trust_store()).build_server_verifier(DNSName("echo-api.amazon.com"))
        verifier.verify(certs[0], certs[1:])
        cached = (certs[0], time.time() + 3600)
        _certs[url] = cached
    sig = base64.b64decode(headers.get("Signature-256", ""))
    cached[0].public_key().verify(sig, body, padding.PKCS1v15(), hashes.SHA256())
