"""A local HTTP server for album art, standing in for HA's media proxy.

`/art/<name>.jpg` is a JPEG made on request: a solid colour picked from the
name (or given as `<rrggbb>` in hex), with a lighter square in the middle so
it's recognisable in a screenshot. The server records the paths requested, so
tests can check what the knob fetched. Give a FakeMediaPlayer track
`picture=server.url("red")`; the knob fetches absolute URLs as they are.

The firmware's HTTP client (cpp-httplib on `host`) connects directly, so the
egress proxy doesn't get in the way of 127.0.0.1.
"""

from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
import io
import threading

from PIL import Image
from PIL import ImageDraw

NAMED_COLOURS = {
    "red": (220, 30, 30),
    "green": (30, 180, 60),
    "blue": (30, 70, 220),
    "yellow": (240, 210, 40),
}


def colour_for(name: str) -> tuple[int, int, int]:
    """The art's main colour.

    A named one, `rrggbb` hex, or one derived from the name.
    """
    if name in NAMED_COLOURS:
        return NAMED_COLOURS[name]
    if len(name) == 6:
        try:
            return tuple(  # type: ignore[return-value]
                int(name[i : i + 2], 16) for i in (0, 2, 4)
            )
        except ValueError:
            pass
    digest = hashlib.sha256(name.encode()).digest()
    return digest[0], digest[1], digest[2]


def make_art(name: str, size: int = 300) -> bytes:
    """A baseline JPEG (the firmware's decoder doesn't do progressive ones)."""
    colour = colour_for(name)
    image = Image.new("RGB", (size, size), colour)
    light = tuple(min(255, c + 100) for c in colour)
    ImageDraw.Draw(image).rectangle(
        (size // 3, size // 3, 2 * size // 3, 2 * size // 3), light
    )
    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()


class ImageServer:
    """Serves generated album art on 127.0.0.1, recording each request."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            """Answers each GET with the art its path names."""

            def do_GET(self) -> None:  # pylint: disable=invalid-name
                server.requests.append(self.path)
                path = self.path.split("?", 1)[0]
                if not (path.startswith("/art/") and path.endswith(".jpg")):
                    self.send_error(404)
                    return
                body = make_art(path[len("/art/") : -len(".jpg")])
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True
        )
        self.thread.start()

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/art/{name}.jpg"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
