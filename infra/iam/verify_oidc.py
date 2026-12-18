#!/usr/bin/env python3
"""Disposable Keycloak Authorization Code + PKCE integration test."""

import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import hmac
import http.cookiejar
from html.parser import HTMLParser


BASE = os.getenv("KEYCLOAK_BASE", "http://127.0.0.1:8180")
REALM = "aurora"
ADMIN_USER = os.environ["AURORA_KEYCLOAK_ADMIN_USERNAME"]
ADMIN_PASSWORD = os.environ["AURORA_KEYCLOAK_ADMIN_PASSWORD"]
REDIRECT = "http://127.0.0.1:8799/callback"


def request(url, method="GET", data=None, headers=None):
    body = None if data is None else urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    with urllib.request.urlopen(req, timeout=10) as response:
        return response.status, response.headers, response.read()


def json_request(url, method="GET", payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as response:
        raw = response.read()
        return response.status, (json.loads(raw) if raw else {})


def admin_token():
    _, _, body = request(
        f"{BASE}/realms/master/protocol/openid-connect/token",
        "POST",
        {"grant_type": "password", "client_id": "admin-cli", "username": ADMIN_USER, "password": ADMIN_PASSWORD},
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    return json.loads(body)["access_token"]


def create_user(token, username, password, role, otp_secret=None):
    credentials = [{"type": "password", "value": password, "temporary": False}]
    payload = {"username": username, "enabled": True, "emailVerified": True, "credentials": credentials}
    status, _ = json_request(f"{BASE}/admin/realms/{REALM}/users", "POST", payload, token)
    assert status == 201
    _, users = json_request(f"{BASE}/admin/realms/{REALM}/users?username={username}", token=token)
    user_id = users[0]["id"]
    _, roles = json_request(f"{BASE}/admin/realms/{REALM}/roles/{role}", token=token)
    status, _ = json_request(f"{BASE}/admin/realms/{REALM}/users/{user_id}/role-mappings/realm", "POST", [roles], token)
    assert status == 204
    return user_id


class Callback(http.server.BaseHTTPRequestHandler):
    code = None
    def do_GET(self):
        Callback.code = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("code", [None])[0]
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *_): pass


def totp(secret):
    counter = int(time.time()) // 30
    digest = hmac.new(base64.b32decode(secret), counter.to_bytes(8, "big"), hashlib.sha1).digest()
    offset = digest[-1] & 15
    return str((int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff) % 1000000).zfill(6)


class LoginFormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.action = None
        self.fields = {}
        self._in_form = False

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "form" and self.action is None:
            self._in_form = True
            self.action = attributes.get("action")
        elif tag == "input" and self._in_form and attributes.get("name"):
            self.fields[attributes["name"]] = attributes.get("value", "")

    def handle_endtag(self, tag):
        if tag == "form":
            self._in_form = False


def authorize(username, password, otp_secret=None):
    verifier = secrets.token_urlsafe(32)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = urllib.parse.urlencode({"client_id": "aurora-web", "response_type": "code", "scope": "openid", "redirect_uri": REDIRECT, "code_challenge": challenge, "code_challenge_method": "S256"})
    # Keycloak binds the login form to an authentication-session cookie set by
    # the authorization endpoint. Keep this jar private to one login attempt.
    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.HTTPRedirectHandler(),
        urllib.request.HTTPCookieProcessor(cookie_jar),
    )
    response = opener.open(f"{BASE}/realms/{REALM}/protocol/openid-connect/auth?{query}")
    html = response.read().decode()
    for form_number in range(2):
        parser = LoginFormParser()
        parser.feed(html)
        if not parser.action:
            raise AssertionError("Keycloak login form did not contain an action")
        action = urllib.parse.unquote(parser.action).replace("&amp;", "&")
        fields = parser.fields
        fields.update({"username": username, "password": password})
        if "otp" in html.lower() and otp_secret:
            fields["otp"] = totp(otp_secret)
        req = urllib.request.Request(action, data=urllib.parse.urlencode(fields).encode(), method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            response = opener.open(req)
            html = response.read().decode()
        except urllib.error.HTTPError as error:
            if error.code not in (301, 302, 303, 307, 308):
                diagnostic = error.read(512).decode("utf-8", "replace")
                raise AssertionError(
                    f"Keycloak login POST failed: HTTP {error.code}; "
                    f"endpoint={urllib.parse.urlsplit(action).path}; "
                    f"response={diagnostic[:200]!r}"
                ) from error
            location = error.headers["Location"]
            if location.startswith(REDIRECT):
                return urllib.parse.parse_qs(urllib.parse.urlparse(location).query)["code"][0], verifier
            response = opener.open(urllib.request.Request(location))
            html = response.read().decode()
    raise AssertionError("Authorization Code + PKCE flow did not complete")


def main():
    token = admin_token()
    secret = "JBSWY3DPEHPK3PXP"
    admin_password = secrets.token_urlsafe(18)
    reviewer_password = secrets.token_urlsafe(18)
    admin_username = f"iam-admin-{secrets.token_hex(4)}"
    reviewer_username = f"iam-reviewer-{secrets.token_hex(4)}"
    admin_id = create_user(token, admin_username, admin_password, "admin")
    reviewer_id = create_user(token, reviewer_username, reviewer_password, "reviewer")
    _, server = 0, http.server.HTTPServer(("127.0.0.1", 8799), Callback)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    admin_code, verifier = authorize(admin_username, admin_password)
    _, _, body = request(f"{BASE}/realms/{REALM}/protocol/openid-connect/token", "POST", {"grant_type": "authorization_code", "client_id": "aurora-web", "code": admin_code, "redirect_uri": REDIRECT, "code_verifier": verifier}, {"Content-Type": "application/x-www-form-urlencoded"})
    access_token = json.loads(body)["access_token"]
    status, _ = json_request("http://127.0.0.1:8181/api/admin/demo/status", token=access_token)
    assert status == 200
    reviewer_code, reviewer_verifier = authorize(reviewer_username, reviewer_password)
    _, _, reviewer_body = request(f"{BASE}/realms/{REALM}/protocol/openid-connect/token", "POST", {"grant_type": "authorization_code", "client_id": "aurora-web", "code": reviewer_code, "redirect_uri": REDIRECT, "code_verifier": reviewer_verifier}, {"Content-Type": "application/x-www-form-urlencoded"})
    reviewer_token = json.loads(reviewer_body)["access_token"]
    try:
        json_request("http://127.0.0.1:8181/api/admin/demo/status", token=reviewer_token)
    except urllib.error.HTTPError as error:
        assert error.code == 403
    else:
        raise AssertionError("Reviewer unexpectedly accessed the admin endpoint")
    print("PASS: Keycloak Authorization Code + PKCE and admin authorization")
    print("PASS: reviewer denied admin endpoint with HTTP 403")
    print("PASS: ephemeral users created", admin_id, reviewer_id)
    server.shutdown()


if __name__ == "__main__":
    main()
