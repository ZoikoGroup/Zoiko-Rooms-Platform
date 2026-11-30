"""Validation that insecure production config refuses to boot.

ZR-AI-SEC/PRIV: secrets must never run as placeholders, and cookies must be
Secure in production.
"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings


def _prod_settings(**overrides) -> Settings:
    base = dict(
        environment="production",
        jwt_secret="a" * 48,
        seed_admin_password="a-secure-password-123",
        cookie_secure=True,
        field_encryption_key=Fernet.generate_key().decode(),
        database_url="sqlite://",
        email_provider="smtp",
        smtp_host="smtp.example.test",
        smtp_username="mailer@example.test",
        smtp_password="test-smtp-password",
    )
    base.update(overrides)
    return Settings(**base)


# --- Email delivery: users silently received nothing while EMAIL_PROVIDER=file ---


def test_production_refuses_file_email_provider():
    with pytest.raises(ValidationError) as exc:
        _prod_settings(email_provider="file")
    assert 'EMAIL_PROVIDER must be "smtp" in production' in str(exc.value)


def test_production_refuses_smtp_without_credentials():
    with pytest.raises(ValidationError) as exc:
        _prod_settings(smtp_password="")
    assert "SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD must be set" in str(exc.value)


def test_email_provider_is_case_and_space_insensitive():
    assert _prod_settings(email_provider="  SMTP ").email_provider == "smtp"


def test_email_provider_typo_is_rejected_everywhere():
    # A typo used to fall back to the file outbox silently, even in development.
    with pytest.raises(ValidationError) as exc:
        Settings(environment="development", database_url="sqlite://", email_provider="smpt")
    assert 'EMAIL_PROVIDER must be "file" or "smtp"' in str(exc.value)


def test_development_still_allows_file_outbox():
    assert Settings(environment="development", database_url="sqlite://", email_provider="file").email_provider == "file"


def test_production_with_secure_config_loads():
    s = _prod_settings()
    assert s.is_production is True
    assert s.cookie_secure is True


def test_production_refuses_cookie_secure_false():
    with pytest.raises(ValidationError) as exc:
        _prod_settings(cookie_secure=False)
    assert "COOKIE_SECURE must be true in production" in str(exc.value)


def test_production_refuses_placeholder_jwt_secret():
    with pytest.raises(ValidationError) as exc:
        _prod_settings(jwt_secret="dev-secret-change-me")
    assert "JWT_SECRET" in str(exc.value)


def test_production_refuses_short_jwt_secret():
    with pytest.raises(ValidationError) as exc:
        _prod_settings(jwt_secret="short")
    assert "JWT_SECRET" in str(exc.value)


def test_production_refuses_placeholder_admin_password():
    with pytest.raises(ValidationError) as exc:
        _prod_settings(seed_admin_password="change-this-password")
    assert "SEED_ADMIN_PASSWORD" in str(exc.value)


def test_development_allows_placeholders():
    # The dev default must keep working so local boot is not blocked.
    s = Settings(environment="development")
    assert s.is_production is False
