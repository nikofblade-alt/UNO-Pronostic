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
        path = self.path.split("?", 1)[0]
        if not path.startswith("/api/"):
            return self._send(404, b"Introuvable", "text/plain; charset=utf-8")
        try:
            length = min(int(self.headers.get("Content-Length", "0")), 4000)
            p = json.loads(self.rfile.read(length) or b"{}")
            result = _api(path, p)
            return self._send(200, json.dumps({"ok": True, **result}, ensure_ascii=False).encode("utf-8"))
        except ValueError as exc:
            return self._send(400, json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8"))
        except Exception as exc:
            return self._send(500, json.dumps({"error": f"Erreur serveur : {exc}"}, ensure_ascii=False).encode("utf-8"))


_scan_lock = threading.Lock()


def _background_scan():
    try:
        from exporter import export_all
        from scanner_foot import scan_football_fifa
        scan_football_fifa()
        export_all()
    except Exception as exc:
        print(f"[Erreur Scan manuel] {exc}")
    finally:
        _scan_lock.release()


def _api(path: str, p: dict) -> dict:
    import actions
    from exporter import export_all
    from memory_vault import answer_android_chat

    if path == "/api/chat":
        message = str(p.get("message", "")).strip()[:300]
        if not message:
            raise ValueError("Message vide.")
        result = {"reply": answer_android_chat(message)}
    elif path == "/api/track":
        result = actions.track_match(str(p.get("match_id", "")), str(p.get("selection", "")))
    elif path == "/api/untrack":
        result = actions.untrack_match(str(p.get("match_id", "")))
    elif path == "/api/manual":
        result = actions.add_manual_match(
            p.get("league", ""), p.get("home", ""), p.get("away", ""), p.get("selection", ""), p.get("odds", "")
        )
    elif path == "/api/settle":
        result = actions.settle_by_score(str(p.get("match_id", "")), p.get("home_score"), p.get("away_score"))
    elif path == "/api/league":
        result = actions.set_league(str(p.get("league_key", "")), bool(p.get("active")))
    elif path == "/api/scan":
        if not _scan_lock.acquire(blocking=False):
            raise ValueError("Une actualisation est déjà en cours.")
        threading.Thread(target=_background_scan, daemon=True).start()
        return {"started": True}
    else:
        raise ValueError("Action inconnue.")
    export_all()
    return result


def start_server() -> threading.Thread:
    port = int(os.getenv("PORT", "8000"))
    httpd = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    print(f"Serveur web actif sur le port {port}")
    return t
