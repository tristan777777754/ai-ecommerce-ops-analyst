#!/usr/bin/env python3
"""Small local webhook receiver for the n8n routing demo.

Run:
  python3 scripts/mock_n8n_webhook.py --port 8899

Then start the agent server with:
  N8N_WEBHOOK_URL=http://127.0.0.1:8899/approved-recommendation python3 webui/server.py
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
EVENT_LOG = ROOT / "outputs" / "mock_n8n_webhook_events.jsonl"


class MockN8nWebhook(BaseHTTPRequestHandler):
    server_version = "MockN8nWebhook/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        print("%s - %s" % (self.address_string(), fmt % args))

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length)
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            payload = {"raw_body": raw_body.decode("utf-8", errors="replace")}

        EVENT_LOG.parent.mkdir(parents=True, exist_ok=True)
        with EVENT_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"path": self.path, "payload": payload}, ensure_ascii=False) + "\n")

        print(json.dumps({"received": True, "path": self.path, "recommendation_id": payload.get("recommendation_id")}, ensure_ascii=False))
        body = json.dumps({"ok": True, "receiver": "mock_n8n_webhook"}).encode("utf-8")
        self.send_response(202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a local mock n8n webhook receiver.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8899)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), MockN8nWebhook)
    print(f"Mock n8n webhook listening at http://{args.host}:{args.port}/approved-recommendation")
    print(f"Events will be appended to {EVENT_LOG}")
    server.serve_forever()


if __name__ == "__main__":
    main()
