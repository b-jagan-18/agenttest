"""QuickBite support bot served over HTTP, to demo testing a deployed bot by URL.

Run:   python examples/quickbite_server.py          (listens on http://localhost:8000)
Test:  agenttest run examples/quickbite_http.yaml   (in a second terminal)

API:   POST /chat  {"session_id": "...", "message": "..."}  ->  {"reply": "..."}
       GET  /health                                         ->  {"status": "ok"}
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from support_bot import SupportBot  # noqa: E402

MAX_SESSIONS = 200          # keep memory bounded: oldest sessions are dropped
MAX_BODY_BYTES = 16_000

sessions: dict[str, SupportBot] = {}
sessions_lock = threading.Lock()


def get_bot(session_id: str) -> SupportBot:
    with sessions_lock:
        if session_id not in sessions:
            if len(sessions) >= MAX_SESSIONS:
                sessions.pop(next(iter(sessions)))
            sessions[session_id] = SupportBot()
        return sessions[session_id]


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"status": "ok"})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/chat":
            return self._send(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY_BYTES:
            return self._send(413, {"error": "request too large"})
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            session_id, message = str(data["session_id"]), str(data["message"])
        except (ValueError, KeyError):
            return self._send(400, {"error": "send JSON with 'session_id' and 'message'"})
        try:
            self._send(200, {"reply": get_bot(session_id).reply(message)})
        except Exception as e:  # the model failed: tell the client instead of hanging up
            self._send(502, {"error": f"model error: {str(e)[:200]}"})

    def log_message(self, fmt, *args):  # quieter console: one line per request
        sys.stderr.write(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}\n")


def main(port: int = 8000):
    # 127.0.0.1 only: this demo server is not meant to be reachable from other machines.
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"QuickBite API on http://localhost:{port}  (POST /chat, GET /health). Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
