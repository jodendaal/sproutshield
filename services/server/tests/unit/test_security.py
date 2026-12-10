
from app.core.security import (
    AuthRateLimiter,
    create_access_token,
    decode_access_token,
    get_password_hash,
    verify_password,
)


def test_password_hashing_roundtrip():
    plain = "my-super-secret-password"
    hashed = get_password_hash(plain)
    assert verify_password(plain, hashed) is True


def test_password_hashing_rejects_wrong_password():
    plain = "my-super-secret-password"
    hashed = get_password_hash(plain)
    assert verify_password("wrong-password", hashed) is False


def test_create_and_decode_access_token():
    user_id = "user-123"
    token = create_access_token(user_id)
    payload = decode_access_token(token)
    assert payload is not None
    assert payload["sub"] == user_id


def test_decode_invalid_token_returns_none():
    assert decode_access_token("not-a-valid-token") is None


def test_decode_tampered_token_returns_none():
    token = create_access_token("user-123")
    tampered = token[:-5] + "XXXXX"
    assert decode_access_token(tampered) is None


def test_auth_rate_limiter_locks_out_email_and_unlocks_after_window():
    now = [1000.0]
    limiter = AuthRateLimiter(clock=lambda: now[0])

    for _ in range(4):
        assert limiter.check_login_allowed("1.2.3.4", "Parent@Example.com") is None
        assert limiter.record_login_failure("parent@example.com") is None

    assert limiter.check_login_allowed("1.2.3.4", "parent@example.com") is None
    lockout = limiter.record_login_failure("  PARENT@example.com ")
    assert lockout == 900

    # Blocked even from a different IP during lockout
    retry_after = limiter.check_login_allowed("5.6.7.8", "parent@example.com")
    assert retry_after == 900

    now[0] += 450.0
    assert limiter.check_login_allowed("5.6.7.8", "parent@example.com") == 450

    # Automatically unlocks once lockout expires
    now[0] += 450.0
    assert limiter.check_login_allowed("5.6.7.8", "parent@example.com") is None


def test_auth_rate_limiter_success_clears_failure_history():
    now = [1000.0]
    limiter = AuthRateLimiter(clock=lambda: now[0])

    for _ in range(4):
        assert limiter.check_login_allowed("1.2.3.4", "parent@example.com") is None
        assert limiter.record_login_failure("parent@example.com") is None

    limiter.record_login_success("PARENT@example.com")

    # Should take a full 5 failures again before locking out
    for _ in range(4):
        assert limiter.check_login_allowed("1.2.3.4", "parent@example.com") is None
        assert limiter.record_login_failure("parent@example.com") is None
    assert limiter.record_login_failure("parent@example.com") == 900


def test_auth_rate_limiter_login_ip_sliding_window():
    now = [1000.0]
    limiter = AuthRateLimiter(clock=lambda: now[0])

    for i in range(20):
        assert limiter.check_login_allowed("10.0.0.1", f"user{i}@example.com") is None

    retry_after = limiter.check_login_allowed("10.0.0.1", "user99@example.com")
    assert retry_after == 900

    # Different IP is unaffected
    assert limiter.check_login_allowed("10.0.0.2", "user99@example.com") is None

    # Window slides after 900s
    now[0] += 900.0
    assert limiter.check_login_allowed("10.0.0.1", "user99@example.com") is None


def test_auth_rate_limiter_register_ip_and_email_windows():
    now = [1000.0]
    limiter = AuthRateLimiter(clock=lambda: now[0])

    # Email limit (5) across different IPs
    for i in range(5):
        assert limiter.check_register_allowed(f"10.0.0.{i}", "TARGET@example.com") is None
    assert limiter.check_register_allowed("10.0.0.99", "target@example.com") == 900

    # IP limit (10) across different emails
    for i in range(10):
        assert limiter.check_register_allowed("192.168.1.10", f"new{i}@example.com") is None
    assert limiter.check_register_allowed("192.168.1.10", "new99@example.com") == 900

    # Window expires
    now[0] += 900.0
    assert limiter.check_register_allowed("192.168.1.10", "target@example.com") is None
