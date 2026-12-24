"""Private one-review relay. Only a disposable reviewer can reach its internal IP."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        # Never forward the proxy bearer token to a redirect target.
        return None


config = json.loads(sys.stdin.readline())
opener = build_opener(NoRedirect)


class Relay(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # no request bodies, credentials or query strings

    def do_POST(self):
        if self.path != "/v1/responses":
            return self.send_error(404)
        size = int(self.headers.get("Content-Length", "0"))
        if size <= 0:
            return self.send_error(400)
        payload = json.loads(self.rfile.read(size))
        if payload.get("model") != config["model"]:
            return self.send_error(400)
        # OCR sends a self-contained diff. Even with shell access disabled,
        # the CLI advertises web search and delegation on some releases.
        payload.update(tools=[], tool_choice="none")
        request = Request(
            config["url"] + self.path,
            data=json.dumps(payload).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + config["key"],
                "Accept": "text/event-stream",
            },
        )
        try:
            upstream = opener.open(request, timeout=config["timeout_seconds"])
        except HTTPError as exc:
            print(exc.code, flush=True)
            return self.send_error(exc.code)
        except OSError:
            print(502, flush=True)
            return self.send_error(502)
        with upstream:
            print(upstream.status, flush=True)
            self.send_response(upstream.status)
            self.send_header("Content-Type", upstream.headers["Content-Type"])
            self.end_headers()
            for line in upstream:
                self.wfile.write(line)
                self.wfile.flush()


with ThreadingHTTPServer((config["bind"], 8111), Relay) as server:
    print("ready", flush=True)
    server.serve_forever()
