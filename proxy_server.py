# proxy_server.py
import argparse
import time
import json
import http.client
from urllib.parse import urlsplit, parse_qs
from http.server import BaseHTTPRequestHandler, HTTPServer

def parse_backends(raw):
    out = []
    for url in raw.split(","):
        u = urlsplit(url.strip())
        host = u.hostname or "127.0.0.1"
        port = u.port or 80
        out.append((host, port))
    return out


class SmartProxy(BaseHTTPRequestHandler):
    server_version = "SmartProxy/1.0"
    # state partajată între toate request-urile
    backends = []
    rr_idx = 0
    cache = {}              # key -> (ts, status, headers, body, backend_tuple)
    cache_ttl = 10
    conns = {}              # (host,port) -> HTTPConnection

    # ---------- Utilitare ----------
    def choose_backend(self):
        b = SmartProxy.backends[SmartProxy.rr_idx % len(SmartProxy.backends)]
        SmartProxy.rr_idx = (SmartProxy.rr_idx + 1) % len(SmartProxy.backends)
        return b

    def get_conn(self, backend):
        if backend not in SmartProxy.conns:
            SmartProxy.conns[backend] = http.client.HTTPConnection(backend[0], backend[1], timeout=10)
        return SmartProxy.conns[backend]

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        return self.rfile.read(length) if length else b""

    def send_with_extra_headers(self, status, headers, body, backend, cache_flag):
        # copiem doar headere sigure
        hop_by_hop = {"transfer-encoding", "connection", "proxy-connection", "keep-alive"}
        self.send_response(status)
        for k, v in headers.items():
            if k.lower() not in hop_by_hop:
                self.send_header(k, v)
        self.send_header("X-Backend", f"{backend[0]}:{backend[1]}")
        self.send_header("X-Cache", cache_flag)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def cache_key(self):
        # cache doar GET; cheia = path + query canonical
        return self.path

    def bypass_cache(self):
        # dacă clientul cere explicit: Header "Cache-Control: no-cache" sau ?nocache=1
        if self.headers.get("Cache-Control", "").lower() == "no-cache":
            return True
        qs = parse_qs(urlsplit(self.path).query)
        return qs.get("nocache", ["0"])[0] == "1"

    def invalidate_cache(self, path_prefix="/employees"):
        # simplu: ștergem toate intrările relevante
        for k in list(SmartProxy.cache.keys()):
            if k.startswith(path_prefix):
                SmartProxy.cache.pop(k, None)

    # ---------- Forward generic ----------
    def forward(self, method):
        backend = self.choose_backend()
        body = b""
        if method in ("POST", "PUT"):
            body = self.read_body()

        # cache doar pentru GET
        if method == "GET" and not self.bypass_cache():
            key = self.cache_key()
            entry = SmartProxy.cache.get(key)
            if entry and (time.time() - entry[0] <= SmartProxy.cache_ttl):
                _, status, hdrs, cached_body, cached_backend = entry
                self.send_with_extra_headers(status, hdrs, cached_body, cached_backend, "HIT")
                return

        # pregătim headere pentru backend
        headers = {k: v for k, v in self.headers.items()}
        headers.pop("Host", None)
        headers.pop("Accept-Encoding", None)  # simplificăm răspunsurile
        headers["Connection"] = "keep-alive"
        if method in ("POST", "PUT"):
            headers["Content-Length"] = str(len(body))

        conn = self.get_conn(backend)
        try:
            conn.request(method, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            resp_body = resp.read()  # trebuie citit complet
            # reconstruim headerele într-un dict simplu
            resp_headers = {k: v for k, v in resp.getheaders()}
            status = resp.status
        except Exception as e:
            # dacă conexiunea a căzut, o refacem o dată
            SmartProxy.conns.pop(backend, None)
            conn = self.get_conn(backend)
            conn.request(method, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            resp_body = resp.read()
            resp_headers = {k: v for k, v in resp.getheaders()}
            status = resp.status

        # cache dacă e GET
        if method == "GET" and not self.bypass_cache() and status == 200:
            key = self.cache_key()
            SmartProxy.cache[key] = (time.time(), status, resp_headers, resp_body, backend)
            self.send_with_extra_headers(status, resp_headers, resp_body, backend, "MISS")
            return

        # invalidăm cache la scrieri
        if method in ("POST", "PUT") and 200 <= status < 300:
            self.invalidate_cache("/employees")

        self.send_with_extra_headers(status, resp_headers, resp_body, backend, "MISS")

    # ---------- Handlere ----------
    def do_GET(self):
        self.forward("GET")

    def do_POST(self):
        self.forward("POST")

    def do_PUT(self):
        self.forward("PUT")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--backends", required=True,
                    help="listă de URL-uri, ex: http://127.0.0.1:5001,http://127.0.0.1:5002")
    ap.add_argument("--cache-ttl", type=int, default=10)
    args = ap.parse_args()

    SmartProxy.backends = parse_backends(args.backends)
    SmartProxy.cache_ttl = args.cache_ttl

    srv = HTTPServer(("127.0.0.1", args.port), SmartProxy)
    print(f"Proxy on 127.0.0.1:{args.port}  -> backends: " +
          ", ".join([f"{h}:{p}" for h, p in SmartProxy.backends]))
    srv.serve_forever()


if __name__ == "__main__":
    main()
