"""Mini serveur web : affiche index.html + data.json et gère le chat Android.
Sur Railway, le port est donné par la variable PORT."""
import base64
import hmac
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _authorized(handler) -> bool:
    """Si APP_PASSWORD est défini, demande un mot de passe (n'importe quel nom d'utilisateur)."""
    pwd = os.getenv("APP_PASSWORD", "")
    if not pwd:
        return True
    header = handler.headers.get("Authorization", "")
    if header.startswith("Basic "):
        try:
            given = base64.b64decode(header[6:]).decode("utf-8").split(":", 1)[-1]
            return hmac.compare_digest(given, pwd)
        except Exception:
            return False
    return False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # logs silencieux
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _deny(self):
        self._send(401, b"Mot de passe requis", "text/plain; charset=utf-8",
                   {"WWW-Authenticate": 'Basic realm="UNO PRONOSTIC"'})

    def do_GET(self):
        if not _authorized(self):
            return self._deny()
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(BASE_DIR, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path == "/data.json":
            from database import get_export_path
            export_path = get_export_path()
            try:
                with open(export_path, "rb") as f:
                    return self._send(200, f.read())
            except FileNotFoundError:
                return self._send(200, b'{"updated_at": "En attente du premier scan..."}')
        if path == "/health":
            return self._send(200, b"ok", "text/plain")
        self._send(404, b"Introuvable", "text/plain; charset=utf-8")

    def do_POST(self):
        if not _authorized(self):
            return self._deny()
        if self.path.split("?", 1)[0] != "/api/chat":
            return self._send(404, b"Introuvable", "text/plain; charset=utf-8")
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4000)
            payload = json.loads(self.rfile.read(length) or b"{}")
            message = str(payload.get("message", "")).strip()[:300]
            if not message:
                return self._send(400, b'{"error": "message vide"}')
            from exporter import export_all
            from memory_vault import answer_android_chat
            reply = answer_android_chat(message)
            export_all()
            return self._send(200, json.dumps({"reply": reply}, ensure_ascii=False).encode("utf-8"))
        except Exception as exc:
            return self._send(500, json.dumps({"error": str(exc)}).encode("utf-8"))


def start_server() -> threading.Thread:
    port = int(os.getenv("PORT", "8000"))
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    print(f"Serveur web actif sur le port {port}")
    return t
