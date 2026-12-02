"""Actions déclenchées depuis la page web : suivre un match, saisie FIFA 1xBet, scores, championnats."""
import json
import uuid
from datetime import datetime, timezone

from database import get_connection, init_db
from memory_vault import get_opposite_selection, similar_fields, store_odds_and_remark
from settlement import settle_match

BOOK_LABELS = {"1xbet": "1xBet", "pinnacle": "Pinnacle"}
API_SELECTIONS = {"HOME", "DRAW", "AWAY"}
MANUAL_SELECTIONS = API_SELECTIONS | {
    "OVER_2.5", "UNDER_2.5", "OVER_1.5", "UNDER_1.5", "BTTS_YES", "BTTS_NO",
}


def _market(sel: str) -> str:
    if sel in API_SELECTIONS:
        return "1X2"
    return "BTTS" if sel.startswith("BTTS") else "OVER_UNDER"


def track_match(match_id: str, selection: str) -> dict:
    """Suit un match avec le choix de l'utilisateur (cote 1xBet, sinon Pinnacle)."""
    if selection not in API_SELECTIONS:
        raise ValueError("Choix invalide.")
    init_db()
    conn = get_connection()
    try:
        row = conn.execute("SELECT * FROM football_matches WHERE match_id = ?", (match_id,)).fetchone()
        if not row:
            raise ValueError("Match introuvable.")
        if row["status"] != "PENDING":
            raise ValueError("Ce match est déjà terminé.")
        odds = json.loads(row["odds_json"] or "{}")
        for book in ("1xbet", "pinnacle"):
            val = (odds.get(book) or {}).get(selection)
            if val:
                break
        else:
            raise ValueError("Aucune cote disponible pour ce choix.")

        win_refs, loss_warns, conf = similar_fields(selection, float(val), conn)
        label = BOOK_LABELS[book]
        conn.execute(
            """
            UPDATE football_matches SET
                tracked = 1, selection = ?, opposite_selection = ?, selected_odds = ?, selected_bookmaker = ?,
                odds_1xbet = ?, odds_pinnacle = ?, similar_win_refs = ?, similar_loss_warnings = ?,
                confidence_score = ?, gemini_foot_reasoning = ?
            WHERE match_id = ?
            """,
            (
                selection, get_opposite_selection(selection), float(val), label,
                (odds.get("1xbet") or {}).get(selection), (odds.get("pinnacle") or {}).get(selection),
                win_refs, loss_warns, conf,
                f"{row['home_team']} vs {row['away_team']} — choix {selection} @ {float(val):.2f} ({label}).",
                match_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return {"tracked": True}


def untrack_match(match_id: str) -> dict:
    init_db()
    conn = get_connection()
    try:
        row = conn.execute("SELECT source, status FROM football_matches WHERE match_id = ?", (match_id,)).fetchone()
        if not row:
            raise ValueError("Match introuvable.")
        if row["status"] != "PENDING":
            raise ValueError("Ce match est déjà terminé.")
        if row["source"] == "MANUAL":
            conn.execute("DELETE FROM football_matches WHERE match_id = ?", (match_id,))
        else:
            conn.execute("UPDATE football_matches SET tracked = 0 WHERE match_id = ?", (match_id,))
        conn.commit()
    finally:
        conn.close()
    return {"tracked": False}


def add_manual_match(league_name: str, home: str, away: str, selection: str, odds) -> dict:
    """Match FIFA / ligue simulée 1xBet saisi à la main."""
    league_name = str(league_name).strip()[:60] or "FIFA 1xBet"
    home, away = str(home).strip()[:60], str(away).strip()[:60]
    if not home or not away:
        raise ValueError("Indique les deux équipes ou joueurs.")
    if selection not in MANUAL_SELECTIONS:
        raise ValueError("Choix invalide.")
    try:
        odds = float(str(odds).replace(",", "."))
    except ValueError:
        raise ValueError("Cote invalide.")
    if not 1.01 <= odds <= 1000:
        raise ValueError("La cote doit être entre 1.01 et 1000.")

    init_db()
    match_id = "manual-" + uuid.uuid4().hex[:12]
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn = get_connection()
    try:
        win_refs, loss_warns, conf = similar_fields(selection, odds, conn)
        conn.execute(
            """
            INSERT INTO football_matches (
                match_id, league_key, league_name, is_fifa, home_team, away_team, kickoff_time,
                odds_1xbet, odds_pinnacle, selection, opposite_selection, selected_odds, selected_bookmaker,
                h2h_summary, recent_form, absences_info, lineup_bench_info,
                gemini_foot_reasoning, similar_win_refs, similar_loss_warnings,
                confidence_score, status, tracked, source, odds_json
            ) VALUES (?, 'manual', ?, 1, ?, ?, ?, ?, NULL, ?, ?, ?, '1xBet',
                      'Saisie manuelle', 'Saisie manuelle', 'Saisie manuelle', 'Saisie manuelle',
                      ?, ?, ?, ?, 'PENDING', 1, 'MANUAL', ?)
            """,
            (
                match_id, league_name, home, away, now_iso,
                odds, selection, get_opposite_selection(selection), odds,
                f"{home} vs {away} ({league_name}) — saisie 1xBet {selection} @ {odds:.2f}.",
                win_refs, loss_warns, conf,
                json.dumps({"1xbet": {selection: odds}, "pinnacle": {}}),
            ),
        )
        store_odds_and_remark(
            match_id=match_id, league_name=league_name, home_team=home, away_team=away,
            market=_market(selection), selection=selection, bookmaker="1xBet", odds_value=odds,
            conn=conn, post_remark=False,
        )
        conn.commit()
    finally:
        conn.close()
    return {"match_id": match_id}


def settle_by_score(match_id: str, home_score, away_score) -> dict:
    try:
        h, a = int(home_score), int(away_score)
    except (TypeError, ValueError):
        raise ValueError("Score invalide.")
    if not (0 <= h <= 99 and 0 <= a <= 99):
        raise ValueError("Score invalide.")

    init_db()
    conn = get_connection()
    row = conn.execute(
        """SELECT match_id, league_name, home_team, away_team, selection, selected_odds, selected_bookmaker, status
           FROM football_matches WHERE match_id = ? AND tracked = 1""",
        (match_id,),
    ).fetchone()
    conn.close()
    if not row:
        raise ValueError("Match introuvable.")
    if row["status"] != "PENDING":
        raise ValueError("Ce match est déjà terminé.")
    won = settle_match(dict(row), h, a)
    return {"won": won, "score": f"{h}-{a}"}


def set_league(league_key: str, active) -> dict:
    init_db()
    conn = get_connection()
    try:
        cur = conn.execute(
            "UPDATE selected_leagues SET active = ? WHERE league_key = ?",
            (1 if active else 0, str(league_key)),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise ValueError("Championnat introuvable.")
    finally:
        conn.close()
    return {"active": bool(active)}
