"""Test complet SANS clé API : simule The Odds API.
Lance : python3 test_pipeline.py   puis ouvre index.html (voir LISEZMOI.txt)."""
import os

os.environ["ODDS_API_KEY"] = "test"
os.environ.setdefault("DB_PATH", "uno_pronostic_test.db")

from database import DB_PATH, init_db  # noqa: E402

if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

import resolver_foot  # noqa: E402
import scanner_foot  # noqa: E402
from exporter import export_all  # noqa: E402
from memory_vault import answer_android_chat  # noqa: E402


class FakeResp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def fake_get(url, params=None, timeout=None):
    sport = url.split("/sports/")[1].split("/")[0]
    if url.endswith("/odds"):
        return FakeResp([{
            "id": f"{sport}-1",
            "home_team": "Equipe A",
            "away_team": "Equipe B",
            "commence_time": "2026-12-01T20:00:00Z",
            "bookmakers": [
                {"key": "pinnacle", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Equipe A", "price": 1.95},
                    {"name": "Equipe B", "price": 4.20},
                    {"name": "Draw", "price": 3.40}]}]},
                {"key": "1xbet", "markets": [{"key": "h2h", "outcomes": [
                    {"name": "Equipe A", "price": 2.05},
                    {"name": "Equipe B", "price": 4.00},
                    {"name": "Draw", "price": 3.30}]}]},
                {"key": "autrebook", "markets": []},
            ],
        }])
    return FakeResp([{
        "id": f"{sport}-1", "completed": True,
        "home_team": "Equipe A", "away_team": "Equipe B",
        "scores": [{"name": "Equipe A", "score": "2"}, {"name": "Equipe B", "score": "1"}],
    }])


scanner_foot.requests.get = fake_get
resolver_foot.requests.get = fake_get

init_db()
print("Scan 1 :", scanner_foot.scan_football_fifa())
print("Scan 2 (doit ajouter 0) :", scanner_foot.scan_football_fifa())
print("Résolution :", resolver_foot.resolve_football_fifa())
print(answer_android_chat("cotes gagnantes ?"))
print("Export :", export_all())
print("TEST OK")
