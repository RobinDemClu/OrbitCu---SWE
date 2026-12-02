"""Serve the results page (and the rest of a folder) over HTTP.

    orbitcu serve                          # http://localhost:8000/ on this computer only
    orbitcu serve --host 0.0.0.0           # also reachable from other devices on the network
    orbitcu serve --dir output --port 8080 --open

The address / opens the results page (carte_statut_fonderies.html) when it is in the folder.
Read-only: only GET and HEAD are answered, nothing outside the folder is served.
"""
from __future__ import annotations

import argparse
import functools
import http.server
from pathlib import Path

PAGE = "carte_statut_fonderies.html"


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server naming)
        if self.path in ("/", "/index.html") and (Path(self.directory) / PAGE).exists():
            self.path = "/" + PAGE
        if self.path == "/healthz":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()

    def end_headers(self):
        # the page is rebuilt every morning: never serve a stale cached copy
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


def make_server(directory: Path, host: str = "127.0.0.1", port: int = 8000) -> http.server.ThreadingHTTPServer:
    handler = functools.partial(Handler, directory=str(Path(directory).resolve()))
    return http.server.ThreadingHTTPServer((host, port), handler)


def main(argv=None):
    p = argparse.ArgumentParser(prog="orbitcu serve", description="Serve the results page over HTTP.")
    p.add_argument("--dir", type=Path, default=Path("output"), help="folder holding %s (default: output)" % PAGE)
    p.add_argument("--host", default="127.0.0.1",
                   help="127.0.0.1 = this computer only (default); 0.0.0.0 = other devices on the network too")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    a = p.parse_args(argv)
    srv = make_server(a.dir, a.host, a.port)
    shown = "localhost" if a.host in ("127.0.0.1", "0.0.0.0") else a.host
    url = f"http://{shown}:{srv.server_address[1]}/"
    print(f"Serving {a.dir.resolve()} at {url} (Ctrl+C to stop)", flush=True)
    if not (a.dir / PAGE).exists():
        # not an error: in the cluster the page appears after the first daily run
        print(f"note: {PAGE} not found in {a.dir} yet; build it with `orbitcu sitemap`", flush=True)
    if a.open:
        import webbrowser
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
