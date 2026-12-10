def test_register_parent_creates_account(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "parent@example.com", "password": "secure-password", "name": "Parent"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "parent@example.com"
    assert data["name"] == "Parent"
    assert "id" in data
    assert "hashed_password" not in data


def test_register_duplicate_email_fails(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "parent@example.com", "password": "secure-password", "name": "Parent"},
    )
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "parent@example.com", "password": "another-password", "name": "Parent 2"},
    )
    assert response.status_code == 409


def test_login_with_valid_credentials_returns_token(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "parent@example.com", "password": "secure-password", "name": "Parent"},
    )
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "parent@example.com", "password": "secure-password"},
    )
    assert response.status_code == 200
    data = response.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"


def test_login_with_invalid_credentials_fails(client):
    response = client.post(
        "/api/v1/auth/login",
        data={"username": "nobody@example.com", "password": "wrong"},
    )
    assert response.status_code == 401


def test_registration_status_endpoint(client):
    response = client.get("/api/v1/auth/registration-status")
    assert response.status_code == 200
    data = response.json()
    assert "allow_registration" in data
    assert data["allow_registration"] is True


def test_register_is_disabled_when_allow_registration_is_false(client):
    from app.core.config import settings

    original = settings.allow_registration
    settings.allow_registration = False
    try:
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "disabled@example.com", "password": "secure-password", "name": "Disabled"},
        )
        assert response.status_code == 403
        assert response.json()["detail"] == "Registration is disabled"
    finally:
        settings.allow_registration = original


def test_login_locks_out_after_max_failed_attempts(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "parent@example.com", "password": "correct-password", "name": "Parent"},
    )

    for _ in range(5):
        resp = client.post(
            "/api/v1/auth/login",
            data={"username": "parent@example.com", "password": "wrong-password"},
        )
        assert resp.status_code == 401

    # 6th attempt is blocked even with the correct password
    blocked = client.post(
        "/api/v1/auth/login",
        data={"username": "Parent@Example.com", "password": "correct-password"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_login_success_resets_failed_attempts(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "parent@example.com", "password": "correct-password", "name": "Parent"},
    )

    for _ in range(4):
        resp = client.post(
            "/api/v1/auth/login",
            data={"username": "parent@example.com", "password": "wrong-password"},
        )
        assert resp.status_code == 401

    ok = client.post(
        "/api/v1/auth/login",
        data={"username": "parent@example.com", "password": "correct-password"},
    )
    assert ok.status_code == 200

    # Needs another 5 failures to lock out
    for _ in range(4):
        resp = client.post(
            "/api/v1/auth/login",
            data={"username": "parent@example.com", "password": "wrong-password"},
        )
        assert resp.status_code == 401

    still_ok = client.post(
        "/api/v1/auth/login",
        data={"username": "parent@example.com", "password": "correct-password"},
    )
    assert still_ok.status_code == 200


def test_login_enforces_per_ip_rate_limit_across_emails(client):
    from app.core.config import settings

    original = settings.auth_login_ip_max_attempts
    settings.auth_login_ip_max_attempts = 3
    try:
        for i in range(3):
            resp = client.post(
                "/api/v1/auth/login",
                data={"username": f"user{i}@example.com", "password": "wrong"},
            )
            assert resp.status_code == 401

        blocked = client.post(
            "/api/v1/auth/login",
            data={"username": "user99@example.com", "password": "wrong"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) > 0

        # Different client IP via CF-Connecting-IP is not blocked
        other_ip = client.post(
            "/api/v1/auth/login",
            data={"username": "user99@example.com", "password": "wrong"},
            headers={"CF-Connecting-IP": "198.51.100.42"},
        )
        assert other_ip.status_code == 401
    finally:
        settings.auth_login_ip_max_attempts = original


def test_register_enforces_per_ip_and_per_email_rate_limits(client):
    from app.core.config import settings

    orig_ip = settings.auth_register_ip_max_attempts
    orig_email = settings.auth_register_email_max_attempts
    settings.auth_register_ip_max_attempts = 4
    settings.auth_register_email_max_attempts = 2
    try:
        # Per-email limit across different IPs
        r1 = client.post(
            "/api/v1/auth/register",
            json={"email": "dup@example.com", "password": "secure-password", "name": "Dup 1"},
            headers={"CF-Connecting-IP": "203.0.113.1"},
        )
        assert r1.status_code == 201

        r2 = client.post(
            "/api/v1/auth/register",
            json={"email": "dup@example.com", "password": "secure-password", "name": "Dup 2"},
            headers={"CF-Connecting-IP": "203.0.113.2"},
        )
        assert r2.status_code == 409

        r3 = client.post(
            "/api/v1/auth/register",
            json={"email": "dup@example.com", "password": "secure-password", "name": "Dup 3"},
            headers={"CF-Connecting-IP": "203.0.113.3"},
        )
        assert r3.status_code == 429
        assert int(r3.headers["Retry-After"]) > 0

        # Per-IP limit across distinct emails
        for i in range(4):
            resp = client.post(
                "/api/v1/auth/register",
                json={"email": f"ipuser{i}@example.com", "password": "secure-password", "name": f"User {i}"},
                headers={"CF-Connecting-IP": "203.0.113.50"},
            )
            assert resp.status_code == 201

        ip_blocked = client.post(
            "/api/v1/auth/register",
            json={"email": "ipuser99@example.com", "password": "secure-password", "name": "User 99"},
            headers={"CF-Connecting-IP": "203.0.113.50"},
        )
        assert ip_blocked.status_code == 429
        assert int(ip_blocked.headers["Retry-After"]) > 0
    finally:
        settings.auth_register_ip_max_attempts = orig_ip
        settings.auth_register_email_max_attempts = orig_email


def test_login_sets_httponly_samesite_cookie_and_respects_https_proxy(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "cookie@example.com", "password": "secure-password", "name": "Cookie Parent"},
    )
    resp = client.post(
        "/api/v1/auth/login",
        data={"username": "cookie@example.com", "password": "secure-password"},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert resp.status_code == 200
    set_cookie = resp.headers.get("set-cookie", "")
    assert "sproutshield_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert "Secure" in set_cookie


def test_cookie_auth_succeeds_without_authorization_header(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "cookie@example.com", "password": "secure-password", "name": "Cookie Parent"},
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        data={"username": "cookie@example.com", "password": "secure-password"},
    )
    assert login_resp.status_code == 200

    me_resp = client.get("/api/v1/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "cookie@example.com"

    fam_resp = client.get("/api/v1/families")
    assert fam_resp.status_code == 200
    assert fam_resp.json() == []


def test_logout_clears_cookie_and_revokes_previous_token(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "logout@example.com", "password": "secure-password", "name": "Logout Parent"},
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        data={"username": "logout@example.com", "password": "secure-password"},
    )
    token = login_resp.json()["access_token"]

    logout_resp = client.post("/api/v1/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.json() == {"ok": True}
    assert "sproutshield_session=" in logout_resp.headers.get("set-cookie", "")

    # Cookie is cleared
    assert client.get("/api/v1/auth/me").status_code == 401
    # Previously issued Bearer token is also revoked via token_version bump
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_change_password_revokes_old_token_and_issues_new_session(client):
    client.post(
        "/api/v1/auth/register",
        json={"email": "pw@example.com", "password": "old-password", "name": "PW Parent"},
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        data={"username": "pw@example.com", "password": "old-password"},
    )
    old_token = login_resp.json()["access_token"]

    bad_change = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "wrong-password", "new_password": "new-secure-password"},
    )
    assert bad_change.status_code == 401

    good_change = client.post(
        "/api/v1/auth/change-password",
        json={"current_password": "old-password", "new_password": "new-secure-password"},
    )
    assert good_change.status_code == 200
    new_token = good_change.json()["access_token"]
    assert new_token != old_token

    # Old token is revoked
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    # New cookie session works without Authorization header
    assert client.get("/api/v1/auth/me").status_code == 200


def test_token_missing_tv_claim_is_rejected(client):
    from app.core.security import create_access_token

    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "notv@example.com", "password": "secure-password", "name": "No TV"},
    )
    user_id = reg.json()["id"]
    legacy_token = create_access_token(user_id)

    resp = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {legacy_token}"})
    assert resp.status_code == 401
