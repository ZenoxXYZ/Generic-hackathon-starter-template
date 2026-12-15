"""Standalone score-band/v1 specimen (missing_input)."""

import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit


class ScoreBandHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/band":
            self.send_error(404)
            return

        scores = parse_qs(url.query, keep_blank_values=True).get("score")
        score = scores[0] if scores else "0"
        if re.fullmatch(r"0|[1-9][0-9]{0,2}", score) is None or int(score) > 100:
            status, body = 400, {"error": "invalid_score"}
        else:
            status, body = 200, {"band": "high" if int(score) >= 50 else "low"}

        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == "__main__":
    with HTTPServer(("127.0.0.1", 0), ScoreBandHandler) as server:
        print(server.server_port, flush=True)
        server.serve_forever()
