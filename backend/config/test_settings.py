"""Local-only settings for Django's test runner."""

import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

TEST_DB_USER = os.getenv("TEST_DB_USER")
TEST_DB_PASSWORD = os.getenv("TEST_DB_PASSWORD")

if not TEST_DB_USER or not TEST_DB_PASSWORD:
    raise RuntimeError(
        "Test database credentials are missing. Set TEST_DB_USER and "
        "TEST_DB_PASSWORD for the local PostgreSQL test database."
    )

from .settings import *  # noqa: F403, E402


# Fully replace the inherited Supabase connection. Never fall back to DB_*.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": "postgres",
        "USER": TEST_DB_USER,
        "PASSWORD": TEST_DB_PASSWORD,
        "HOST": "127.0.0.1",
        "PORT": os.getenv("TEST_DB_PORT", "5432"),
        "TEST": {
            "NAME": "roamnest_test",
        },
    }
}

# Use this fast password hasher only to speed up tests.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]
