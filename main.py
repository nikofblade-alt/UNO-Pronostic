import os
import time
from datetime import datetime

# Charge .env AVANT d'importer les autres modules (DB_PATH, etc.)
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import schedule

from database import init_db
from exporter import export_all
from resolver_foot import resolve_football_fifa
from scanner_foot import scan_football_fifa
from server import start_server

SCAN_HOURS = int(os.getenv("SCAN_INTERVAL_HOURS", "2"))
RESOLVE_MIN = int(os.getenv("RESOLVE_INTERVAL_MINUTES", "30"))


def cycle_scan() -> None:
    print(f"[{datetime.now().isoformat()}] Scan automatique Football/FIFA...")
    try:
        scan_football_fifa()
    except Exception as exc:
        print(f"[Erreur Scan] {exc}")
    try:
        export_all()
    except Exception as exc:
        print(f"[Erreur Export] {exc}")


def cycle_resolve() -> None:
    print(f"[{datetime.now().isoformat()}] Vérification automatique résultats & scores exacts...")
    try:
        resolve_football_fifa()
    except Exception as exc:
        print(f"[Erreur Résolution] {exc}")
    try:
        export_all()
    except Exception as exc:
        print(f"[Erreur Export] {exc}")


def run() -> None:
    init_db()
    start_server()
    cycle_scan()
    cycle_resolve()

    schedule.every(SCAN_HOURS).hours.do(cycle_scan)
    schedule.every(RESOLVE_MIN).minutes.do(cycle_resolve)

    print("UNO PRONOSTIC robot actif 24/24...")
    while True:
        schedule.run_pending()
        time.sleep(15)


if __name__ == "__main__":
    run()
