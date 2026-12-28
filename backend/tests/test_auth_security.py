import hashlib
import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from backend.services import admin as admin_service
from backend.services import auth as auth_service
from backend.services.auth import (
    _absolute_ttl,
    _idle_ttl,
    hash_password,
    require_csrf,
    verify_password,
)


class FakeDb:
    def __init__(self, csrf_hash):
        self.csrf_hash = csrf_hash

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def scalar(self, statement):
        if self.csrf_hash is None:
            return None
        return SimpleNamespace(csrf_token_hash=self.csrf_hash)


class TestAuthSecurity(unittest.IsolatedAsyncioTestCase):
    async def test_password_hash_round_trip(self):
        encoded = await hash_password("correct horse battery staple")
        self.assertNotEqual(encoded, "correct horse battery staple")
        self.assertTrue(await verify_password("correct horse battery staple", encoded))
        self.assertFalse(await verify_password("wrong password", encoded))

    async def test_csrf_requires_session_bound_double_submit_token(self):
        token = "same-token"
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        original = auth_service.get_settings
        auth_service.get_settings = lambda: SimpleNamespace(ENVIRONMENT="development", CORS_ALLOWED_ORIGINS="http://localhost:5173")
        try:
            request = SimpleNamespace(
                cookies={"odinforce_session": "session-token", "odinforce_csrf": token},
                headers={"X-CSRF-Token": token},
                app=SimpleNamespace(state=SimpleNamespace(postgres_session_factory=lambda: FakeDb(digest))),
            )
            await require_csrf(request)
        finally:
            auth_service.get_settings = original

    async def test_csrf_rejects_missing_or_mismatched_token(self):
        original = auth_service.get_settings
        auth_service.get_settings = lambda: SimpleNamespace(ENVIRONMENT="development", CORS_ALLOWED_ORIGINS="http://localhost:5173")
        try:
            request = SimpleNamespace(
                cookies={"odinforce_session": "session-token", "odinforce_csrf": "cookie-token"},
                headers={"X-CSRF-Token": "different-token"},
                app=SimpleNamespace(state=SimpleNamespace(postgres_session_factory=lambda: FakeDb("unused"))),
            )
            with self.assertRaises(HTTPException) as context:
                await require_csrf(request)
            self.assertEqual(context.exception.status_code, 403)
        finally:
            auth_service.get_settings = original

    def test_guest_and_account_session_policies_are_separate(self):
        original = auth_service.get_settings
        auth_service.get_settings = lambda: SimpleNamespace(
            AUTH_GUEST_IDLE_MINUTES=30,
            AUTH_GUEST_MAX_HOURS=12,
            AUTH_USER_IDLE_HOURS=12,
            AUTH_USER_REMEMBER_IDLE_DAYS=7,
            AUTH_USER_MAX_DAYS=30,
        )
        try:
            self.assertNotEqual(_idle_ttl(True), _idle_ttl(False))
            self.assertNotEqual(_absolute_ttl(True), _absolute_ttl(False))
            self.assertGreater(_idle_ttl(False, remember_me=True), _idle_ttl(False))
        finally:
            auth_service.get_settings = original


class TestAdminSecurity(unittest.TestCase):
    def test_admin_key_is_required_and_compared(self):
        original = admin_service.get_settings
        admin_service.get_settings = lambda: SimpleNamespace(ADMIN_API_KEY="expected-admin-key")
        try:
            with self.assertRaises(HTTPException) as context:
                admin_service.require_admin(SimpleNamespace(headers={"X-Admin-API-Key": "wrong"}))
            self.assertEqual(context.exception.status_code, 403)
            admin_service.require_admin(SimpleNamespace(headers={"X-Admin-API-Key": "expected-admin-key"}))
        finally:
            admin_service.get_settings = original

    def test_admin_routes_fail_closed_when_key_is_not_configured(self):
        original = admin_service.get_settings
        admin_service.get_settings = lambda: SimpleNamespace(ADMIN_API_KEY=None)
        try:
            with self.assertRaises(HTTPException) as context:
                admin_service.require_admin(SimpleNamespace(headers={}))
            self.assertEqual(context.exception.status_code, 503)
        finally:
            admin_service.get_settings = original


if __name__ == "__main__":
    unittest.main()
