"""Bridge the shared local tracker identity to the native MCP clients in this lane."""

import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class MCP(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/mcp":
            return self.send_error(404)
        size = int(self.headers.get("Content-Length", "0"))
        if size <= 0:
            return self.send_error(413)
        conn = http.client.HTTPConnection("127.0.0.1", 3337, timeout=20)
        conn.request(
            "POST",
            "/mcp",
            body=self.rfile.read(size),
            headers={
                "Authorization": "Bearer lin_test_orchestrator",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
        )
        response = conn.getresponse()
        data = response.read()
        conn.close()
        self.send_response(response.status)
        self.send_header(
            "Content-Type", response.getheader("content-type", "application/json")
        )
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


ThreadingHTTPServer(("127.0.0.1", 3338), MCP).serve_forever()
