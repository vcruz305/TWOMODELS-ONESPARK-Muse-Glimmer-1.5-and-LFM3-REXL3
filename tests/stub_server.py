"""Stand-in for a rexl3-serve server in offline lifecycle tests: waits, then serves /health,
/v1/models and /metrics on the given port. No GPU, no model, no key.

usage: stub_server.py PORT DELAY_SECONDS
"""
import http.server
import json
import sys
import time

port, delay = int(sys.argv[1]), float(sys.argv[2])
time.sleep(delay)   # the port refuses connections until the "server" is ready, like the real ones


class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, status, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._send(200, json.dumps({"status": "ok", "diverged": 0}), "application/json")
        elif path == "/v1/models":
            self._send(200, json.dumps({"object": "list", "data": [
                {"id": "stub-model", "object": "model", "owned_by": "stub"}]}), "application/json")
        elif path == "/metrics":
            self._send(200, "rexl3_active_sequences 0\nrexl3_requests_total 0\n", "text/plain; version=0.0.4")
        else:
            self._send(404, json.dumps({"error": "not found"}), "application/json")

    def log_message(self, format, *args):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
