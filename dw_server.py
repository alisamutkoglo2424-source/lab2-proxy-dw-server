#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# -----------------------------
# Date "warehouse" in-memory
# -----------------------------
EMPLOYEES = [
    {"id": 1, "name": "Ana",   "role": "dev"},
    {"id": 2, "name": "Mihai", "role": "qa"},
    {"id": 3, "name": "Ioana", "role": "pm"},
]
_next_id = 4


def _as_xml(obj) -> str:
    """Serializare minimală la XML pentru răspunsuri."""
    if isinstance(obj, list):
        items = "\n".join(_as_xml(item) for item in obj)
        return f"<employees>\n{items}\n</employees>\n"
    if isinstance(obj, dict):
        parts = []
        parts.append("  <employee>")
        for k, v in obj.items():
            parts.append(f"    <{k}>{v}</{k}>")
        parts.append("  </employee>")
        return "\n".join(parts)
    # fallback simplu
    return f"<value>{obj}</value>"


class DWHandler(BaseHTTPRequestHandler):
    server_version = "DW/1.0"

    # ------------- helpers -------------
    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw)

    def _writex(self, payload, fmt="json", status=200):
        if fmt == "xml":
            body = _as_xml(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/xml")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:  # json (default)
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def _route(self):
        """Return (path_parts, query_dict, format)."""
        u = urlparse(self.path)
        parts = [p for p in u.path.split("/") if p]
        q = parse_qs(u.query)
        fmt = (q.get("format", ["json"])[0] or "json").lower()
        if fmt not in ("json", "xml"):
            fmt = "json"
        return parts, q, fmt

    # ------------- HTTP methods -------------

    def do_GET(self):
        parts, q, fmt = self._route()

        # GET /employees?limit=N&format=json|xml
        if len(parts) == 1 and parts[0] == "employees":
            limit = None
            if "limit" in q:
                try:
                    limit = max(0, int(q["limit"][0]))
                except Exception:
                    limit = None
            data = EMPLOYEES if limit is None else EMPLOYEES[:limit]
            self._writex(data, fmt=fmt, status=200)
            return

        # GET /employees/{id}
        if len(parts) == 2 and parts[0] == "employees":
            try:
                emp_id = int(parts[1])
            except ValueError:
                self.send_error(400, "Bad employee id")
                return
            for emp in EMPLOYEES:
                if emp["id"] == emp_id:
                    self._writex(emp, fmt=fmt, status=200)
                    return
            self.send_error(404, "Employee not found")
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        parts, q, fmt = self._route()

        # POST /employees  (JSON body: { "name": "...", "role": "..." })
        if len(parts) == 1 and parts[0] == "employees":
            try:
                data = self._read_json_body()
                global _next_id
                new_emp = {
                    "id": int(data.get("id", _next_id)),
                    "name": str(data.get("name", "unknown")),
                    "role": str(data.get("role", "unknown")),
                }
                # dacă s-a setat id custom, ținem minte următorul id liber
                _next_id = max(_next_id, new_emp["id"] + 1)
                EMPLOYEES.append(new_emp)
                self._writex(new_emp, fmt=fmt, status=201)
            except Exception as e:
                self.send_error(400, f"Invalid JSON body: {e}")
            return

        self.send_error(404, "Not Found")

    def do_PUT(self):
        parts, q, fmt = self._route()

        # PUT /employees/{id}  (JSON body cu câmpurile de actualizat)
        if len(parts) == 2 and parts[0] == "employees":
            try:
                emp_id = int(parts[1])
            except ValueError:
                self.send_error(400, "Bad employee id")
                return

            # găsim employee
            target = None
            for emp in EMPLOYEES:
                if emp["id"] == emp_id:
                    target = emp
                    break

            if target is None:
                self.send_error(404, "Employee not found")
                return

            try:
                patch = self._read_json_body()
                # actualizăm doar câmpurile permise
                for key in ("name", "role"):
                    if key in patch:
                        target[key] = str(patch[key])
                self._writex(target, fmt=fmt, status=200)
            except Exception as e:
                self.send_error(400, f"Invalid JSON body: {e}")
            return

        self.send_error(404, "Not Found")

    # ------------- cosmetic -------------

    def log_message(self, fmt, *args):
        # log similar cu BaseHTTPRequestHandler, păstrat ca să semene cu screenshot-urile tale
        sys.stdout.write(
            '%s - - [%s] "%s" %s -\n'
            % (self.address_string(), time.strftime("%d/%b/%Y %H:%M:%S"),
               fmt % args, getattr(self, "_last_status", "-"))
        )

    # interceptăm send_response ca să știm codul pentru log
    def send_response(self, code, message=None):
        self._last_status = code
        super().send_response(code, message)


def main():
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=5001)
    args = p.parse_args()

    addr = ("127.0.0.1", args.port)
    httpd = ThreadingHTTPServer(addr, DWHandler)
    print(f"DW server on {addr[0]}:{addr[1]}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
