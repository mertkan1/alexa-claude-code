import http.client
import json

from alexa_claude.notifier import Notifier


class Voice:
    local = False


def post(port, token, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json", "X-Alexa-Claude-Token": token}
    if host:
        headers["Host"] = host
    c.request("POST", "/tool", json.dumps({"name": "x"}), headers)
    return c.getresponse().status


def test_needs_secret_and_local_host(conf):
    n = Notifier(conf, Voice())
    port = n.serve(lambda name, args: "ran").server_port
    assert post(port, n.token) == 200
    assert post(port, "") == 403
    assert post(port, "wrong") == 403
    assert post(port, n.token, host=f"attacker.example:{port}") == 403  # DNS rebinding
    assert (conf["state"] / "tools_token").read_text() == n.token
