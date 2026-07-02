from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "webui"))

import server  # noqa: E402
from scripts import n8n_workflow1_runner as runner  # noqa: E402


class SecurityConfigurationTest(unittest.TestCase):
    def test_web_api_bearer_token_validation(self) -> None:
        self.assertTrue(server.bearer_token_is_valid("Bearer correct", "correct"))
        self.assertTrue(server.bearer_token_is_valid("bearer correct", "correct"))
        self.assertFalse(server.bearer_token_is_valid("Bearer wrong", "correct"))
        self.assertFalse(server.bearer_token_is_valid(None, "correct"))

    def test_web_server_rejects_public_bind_without_token(self) -> None:
        server.validate_bind_config("127.0.0.1", "")
        server.validate_bind_config("::1", "")
        server.validate_bind_config("0.0.0.0", "configured")
        with self.assertRaises(RuntimeError):
            server.validate_bind_config("0.0.0.0", "")

    def test_local_request_rejects_cross_origin_and_dns_rebinding_hosts(self) -> None:
        self.assertTrue(server.local_request_is_allowed("127.0.0.1:8787", None))
        self.assertTrue(
            server.local_request_is_allowed(
                "localhost:8787", "http://localhost:8787"
            )
        )
        self.assertFalse(
            server.local_request_is_allowed(
                "localhost:8787", "https://attacker.example"
            )
        )
        self.assertFalse(
            server.local_request_is_allowed(
                "attacker.example:8787", "https://attacker.example:8787"
            )
        )

    def test_runner_bearer_token_validation(self) -> None:
        self.assertTrue(runner.bearer_token_is_valid("Bearer correct", "correct"))
        self.assertFalse(runner.bearer_token_is_valid("Basic correct", "correct"))
        self.assertFalse(runner.bearer_token_is_valid("Bearer wrong", "correct"))

    def test_runner_rejects_cross_origin_local_requests(self) -> None:
        self.assertTrue(runner.local_request_is_allowed("127.0.0.1:8788", None))
        self.assertFalse(
            runner.local_request_is_allowed(
                "localhost:8788", "https://attacker.example"
            )
        )
        self.assertFalse(runner.local_request_is_allowed("attacker.example:8788", None))

    def test_request_limit_is_bounded(self) -> None:
        with patch.dict(os.environ, {"MAX_REQUEST_BYTES": "999999999"}):
            self.assertEqual(server.max_request_bytes(), 10_485_760)
            self.assertEqual(runner.max_request_bytes(), 10_485_760)
        with patch.dict(os.environ, {"MAX_REQUEST_BYTES": "invalid"}):
            self.assertEqual(server.max_request_bytes(), server.DEFAULT_MAX_REQUEST_BYTES)
            self.assertEqual(runner.max_request_bytes(), runner.DEFAULT_MAX_REQUEST_BYTES)

    def test_debug_response_is_owner_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            debug_file = Path(directory) / "debug.json"
            with patch.object(server, "DEBUG_RESPONSE_FILE", debug_file):
                server.write_private_debug_response({"sensitive": True})
            self.assertEqual(debug_file.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
