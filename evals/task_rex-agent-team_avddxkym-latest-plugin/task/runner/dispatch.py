"""Give each initial Rex launcher its own Hub route before any model receives a prompt."""

from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket


def serve(endpoint, routes, on_ready):
    """Close the enrollment socket before releasing any credentials to native clients."""
    waiting = {}
    with ExitStack() as connections:
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(endpoint)
            try:
                os.chmod(endpoint, 0o666)
                listener.listen(len(routes))
                on_ready()
                while len(waiting) < len(routes):
                    client = connections.enter_context(listener.accept()[0])
                    with client.makefile("rb") as stream:
                        seat = stream.readline().decode().strip()
                    if seat in waiting or seat not in routes:
                        raise ValueError("Duplicate or unknown initial seat")
                    waiting[seat] = client
            finally:
                os.unlink(endpoint)
        for seat, client in waiting.items():
            client.sendall(json.dumps(routes[seat]).encode())


if __name__ == "__main__":
    path = Path("/root/rex-start.json")
    routes = json.loads(path.read_text())
    path.unlink()
    serve("/run/rex-start.sock", routes, lambda: None)
