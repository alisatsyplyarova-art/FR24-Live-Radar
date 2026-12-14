import logging
import tempfile
import unittest
from pathlib import Path

from fr24_collector.core.diagnostics import (
    RedactingFormatter,
    configure_logging,
    redact_sensitive_text,
)


class SecretRedactionTests(unittest.TestCase):
    def test_redacts_headers_json_values_and_bearer_tokens(self):
        message = (
            'Cookie: session=private; Authorization=Bearer abc.def; '
            '"api_key":"private-key" password=hunter2'
        )
        safe = redact_sensitive_text(message)
        for secret in ("session=private", "abc.def", "private-key", "hunter2"):
            self.assertNotIn(secret, safe)
        self.assertGreaterEqual(safe.count("[REDACTED]"), 4)

    def test_redacts_sensitive_url_query_values(self):
        safe = redact_sensitive_text(
            "https://example.test/feed?access_token=abc123&view=live&api_key=xyz"
        )
        self.assertNotIn("abc123", safe)
        self.assertNotIn("xyz", safe)
        self.assertIn("view=live", safe)

    def test_formatter_redacts_exception_traceback(self):
        formatter = RedactingFormatter("%(message)s")
        try:
            raise RuntimeError("request failed Authorization: Bearer private-token")
        except RuntimeError:
            record = logging.LogRecord(
                "test", logging.ERROR, __file__, 1, "failure", (), __import__("sys").exc_info()
            )
        rendered = formatter.format(record)
        self.assertNotIn("private-token", rendered)
        self.assertIn("[REDACTED]", rendered)


class LoggingConfigurationTests(unittest.TestCase):
    def test_configures_utf8_rotating_log_file(self):
        with tempfile.TemporaryDirectory() as directory:
            logger = configure_logging(directory, max_bytes=1024, backup_count=2)
            try:
                logger.info("Проверка Cookie: private-value")
                for handler in logger.handlers:
                    handler.flush()
                content = (Path(directory) / "fr24-collector.log").read_text(encoding="utf-8")
                self.assertIn("Проверка", content)
                self.assertNotIn("private-value", content)
            finally:
                for handler in tuple(logger.handlers):
                    logger.removeHandler(handler)
                    handler.close()

    def test_rejects_invalid_rotation_limits(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                configure_logging(directory, max_bytes=0)


if __name__ == "__main__":
    unittest.main()
