from datetime import datetime, timedelta, timezone

import pytest

from alexa_claude import alexa_verify


def req(app, age=0):
    ts = (datetime.now(timezone.utc) - timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"request": {"timestamp": ts}, "context": {"System": {"application": {"applicationId": app}}}}


def test_accepts_known_fresh():
    alexa_verify.verify({}, b"", req("a"), ["a"], check_signature=False)


def test_rejects_unknown_skill_and_old_request():
    with pytest.raises(ValueError):
        alexa_verify.verify({}, b"", req("b"), ["a"], check_signature=False)
    with pytest.raises(ValueError):
        alexa_verify.verify({}, b"", req("a", age=400), ["a"], check_signature=False)


def test_signature_required_by_default():
    with pytest.raises(ValueError, match="certificate"):
        alexa_verify.verify({"SignatureCertChainUrl": "https://evil.example/echo.api/x"}, b"", req("a"), ["a"])
