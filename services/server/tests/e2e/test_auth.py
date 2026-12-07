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
