import os
from datetime import datetime, timezone

import requests

from database import get_connection, init_db
from settlement import settle_match

BASE_URL = "https://api.the-odds-api.com/v4"


def _resolve_league(sport_key: str, pending: dict, api_key: str, days_from: int) -> int:
    resp = requests.get(
        f"{BASE_URL}/sports/{sport_key}/scores",
        params={"apiKey": api_key, "daysFrom": days_from},
        timeout=20,
    )
    resp.raise_for_status()

    resolved = 0
    for ev in resp.json():
        mid = ev.get("id")
        if mid not in pending or not ev.get("completed"):
            continue

        home_s = away_s = None
        for sc in ev.get("scores") or []:
            try:
                value = int(sc["score"]) if sc.get("score") is not None else None
            except (ValueError, TypeError):
                value = None
            if value is None:
                continue
            if sc.get("name") == ev.get("home_team"):
                home_s = value
            elif sc.get("name") == ev.get("away_team"):
                away_s = value

        if home_s is None or away_s is None:
            continue
        settle_match(pending[mid], home_s, away_s)
        resolved += 1
    return resolved


def resolve_football_fifa(days_from: int = 2) -> int:
    """Résout uniquement les matchs SUIVIS (source API) dont le coup d'envoi est passé."""
    api_key = os.getenv("ODDS_API_KEY", "")
    if not api_key:
        raise ValueError("ODDS_API_KEY est vide.")

    init_db()
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_connection()
    rows = conn.execute(
        """
        SELECT match_id, league_key, league_name, home_team, away_team,
               selection, selected_odds, selected_bookmaker
        FROM football_matches
        WHERE status = 'PENDING' AND tracked = 1 AND source = 'API'
          AND selection != '' AND kickoff_time <= ?
        """,
        (now_iso,),
    ).fetchall()
    conn.close()
    pending = {r["match_id"]: dict(r) for r in rows}
    if not pending:
        return 0

    leagues = {m["league_key"] for m in pending.values()}
    resolved_total = 0
    for sport_key in leagues:
        try:
            resolved_total += _resolve_league(sport_key, pending, api_key, days_from)
        except requests.RequestException as exc:
            print(f"[Resolver Foot] {sport_key} ignoré : {exc}")

    print(f"[Resolver Foot] {resolved_total} match(s) résolu(s).")
    return resolved_total
