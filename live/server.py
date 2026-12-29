"""Yerel canlı panel sunucusu (stdlib, anahtarsız, salt okunur).

Kullanim:
    python -m desk.live.server --port 8765

Tarayici http://127.0.0.1:8765/ adresini 30 sn'de bir yeniler; veriler
dogrudan Binance/OKX/Bybit acik API'lerinden cekilir, state.json yerel
masa ozetini saglar. Private endpoint veya anahtar kullanilmaz.
"""

import argparse
import functools
import http.server
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/state"):
            p = os.path.join(HERE, "state.json")
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {"updated_tr": "—", "last_scan": "yerel durum yok"}
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/", ""):
            self.path = "/index.html"
        return super().do_GET()

    def log_message(self, fmt, *args):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    h = functools.partial(Handler, directory=HERE)
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), h) as srv:
        print(f"Canli panel: http://127.0.0.1:{args.port}/")
        srv.serve_forever()


if __name__ == "__main__":
    main()
