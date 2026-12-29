import unittest

from pydantic import ValidationError

from app.config import Settings


FERNET_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
JWT_SECRET = "0123456789abcdef0123456789abcdef"
BCRYPT_HASH = "$2b$12$" + "a" * 53


def make_settings(**overrides):
    values = {
        "_env_file": None,
        "app_env": "development",
        "database_url": "sqlite:///./test.db",
        "jwt_secret": JWT_SECRET,
        "admin_password_hash": "development-placeholder",
        "fernet_key": FERNET_KEY,
        "allowed_origins": "http://localhost:5173",
    }
    values.update(overrides)
    return Settings(**values)


class ProductionConfigurationTests(unittest.TestCase):
    def test_development_allows_sqlite(self):
        settings = make_settings()
        self.assertEqual(settings.app_env, "development")
        self.assertEqual(settings.database_url, "sqlite:///./test.db")

    def test_production_accepts_explicit_secure_configuration(self):
        settings = make_settings(
            app_env="production",
            database_url="postgresql://ucr:secret@db.example/ucr",
            admin_password_hash=BCRYPT_HASH,
            allowed_origins="https://dashboard.example",
        )
        self.assertEqual(settings.app_env, "production")
        self.assertEqual(settings.cors_origins, ["https://dashboard.example"])

    def test_production_rejects_sqlite(self):
        with self.assertRaises(ValidationError):
            make_settings(app_env="production", admin_password_hash=BCRYPT_HASH)

    def test_production_rejects_placeholder_jwt_secret(self):
        with self.assertRaises(ValidationError):
            make_settings(
                app_env="production",
                database_url="postgresql://db",
                admin_password_hash=BCRYPT_HASH,
                jwt_secret="replace-with-a-long-secret-value-123",
            )

    def test_production_rejects_non_bcrypt_admin_hash(self):
        with self.assertRaises(ValidationError):
            make_settings(
                app_env="production",
                database_url="postgresql://db",
                admin_password_hash="development-placeholder",
            )

    def test_production_rejects_wildcard_cors(self):
        with self.assertRaises(ValidationError):
            make_settings(
                app_env="production",
                database_url="postgresql://db",
                admin_password_hash=BCRYPT_HASH,
                allowed_origins="*",
            )

    def test_production_rejects_empty_cors(self):
        with self.assertRaises(ValidationError):
            make_settings(
                app_env="production",
                database_url="postgresql://db",
                admin_password_hash=BCRYPT_HASH,
                allowed_origins=" , ",
            )

    def test_rejects_invalid_fernet_key_in_all_environments(self):
        with self.assertRaises(ValidationError):
            make_settings(fernet_key="not-a-valid-fernet-key")

    def test_rejects_unknown_environment(self):
        with self.assertRaises(ValidationError):
            make_settings(app_env="prod")


if __name__ == "__main__":
    unittest.main()
