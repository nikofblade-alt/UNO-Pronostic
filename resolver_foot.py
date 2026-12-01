import os

import requests

from database import get_connection, init_db
from exact_scores_module import record_exact_score_cycle
from memory_vault import record_match_result_memory

BASE_URL = "https://api.the-odds-api.com/v4"


def _resolve_league(sport_key: str, pending: dict, api_key: str, days_from: int) -> int:
    resp = requests.get(
        f"{BASE_URL}/sports/{sport_key}/scores",
        params={"apiKey": api_key, "daysFrom": days_from},
        timeout=20,
    )
    resp.raise_for_status()
    events = resp.json()

    resolved = 0
    for ev in events:
        mid = ev.get("id")
        if mid not in pending or not ev.get("completed"):
            continue

        home_s = None
        away_s = None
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

        info = pending[mid]
        sel = info["selection"]
        odds_val = float(info["selected_odds"])
        bk_val = info["selected_bookmaker"]
        lg_name = info["league_name"]
        h_team = info["home_team"]
        a_team = info["away_team"]

        if sel == "HOME":
            won = home_s > away_s
        elif sel == "AWAY":
            won = away_s > home_s
        elif sel == "DRAW":
            won = home_s == away_s
        else:
            won = False

        status = "WON" if won else "LOST"
        exact_score = f"{home_s}-{away_s}"
        total_goals = home_s + away_s
        ou_ctx = "OVER 2.5" if total_goals >= 3 else "UNDER 2.5"
        btts_ctx = "BTTS YES" if (home_s > 0 and away_s > 0) else "BTTS NO"
        x1x1_ctx = "1x1 validé" if exact_score == "1-1" else f"Score {exact_score}"

        # Connexion courte + commit AVANT d'appeler les autres modules
        # (sinon SQLite bloque : « database is locked »)
        conn = get_connection()
        try:
            conn.execute(
                """
                UPDATE football_matches
                SET status = ?, final_score = ?, settled_at = CURRENT_TIMESTAMP
                WHERE match_id = ?
                """,
                (status, exact_score, mid),
            )
            conn.commit()
        finally:
            conn.close()

        record_match_result_memory(
            match_id=mid,
            league_name=lg_name,
            match_name=f"{h_team} vs {a_team}",
            selection=sel,
            odds=odds_val,
            bookmaker=bk_val,
            won=won,
            final_score=exact_score,
        )

        record_exact_score_cycle(
            match_id=mid,
            league_name=lg_name,
            home_team=h_team,
            away_team=a_team,
            exact_score=exact_score,
            repeated_odds_chain=f"{sel} @ {odds_val:.2f} ({bk_val})",
            analysis_1x1=x1x1_ctx,
            over_under_context=ou_ctx,
            btts_context=btts_ctx,
        )
        resolved += 1
    return resolved


def resolve_football_fifa(days_from: int = 2) -> int:
    api_key = os.getenv("ODDS_API_KEY", "")
    if not api_key:
        raise ValueError("ODDS_API_KEY est vide.")

    init_db()
    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        SELECT match_id, league_key, league_name, home_team, away_team,
               selection, selected_odds, selected_bookmaker
        FROM football_matches
        WHERE status = 'PENDING'
        """
    )
    pending = {r["match_id"]: dict(r) for r in cur.fetchall()}
    conn.close()

    if not pending:
        return 0

    by_league = {}
    for m in pending.values():
        by_league.setdefault(m["league_key"], []).append(m)

    resolved_total = 0
    for sport_key in by_league:
        try:
            resolved_total += _resolve_league(sport_key, pending, api_key, days_from)
        except requests.RequestException as exc:
            print(f"[Resolver Foot] {sport_key} ignoré : {exc}")

    print(f"[Resolver Foot] {resolved_total} match(s) résolu(s).")
    return resolved_total
