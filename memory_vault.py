from datetime import datetime, timezone
from typing import Optional

from database import get_connection, init_db


def get_opposite_selection(selection: str) -> str:
    s = selection.strip().upper()
    opposites = {
        "HOME": "AWAY / DRAW",
        "AWAY": "HOME / DRAW",
        "DRAW": "HOME / AWAY",
        "OVER_2.5": "UNDER_2.5",
        "UNDER_2.5": "OVER_2.5",
        "OVER_1.5": "UNDER_1.5",
        "UNDER_1.5": "OVER_1.5",
        "BTTS_YES": "BTTS_NO",
        "BTTS_NO": "BTTS_YES",
    }
    return opposites.get(s, "OPPOSITION")


def store_odds_and_remark(
    match_id: str,
    league_name: str,
    home_team: str,
    away_team: str,
    market: str,
    selection: str,
    bookmaker: str,
    odds_value: float,
    conn=None,
    post_remark: bool = True,
) -> dict:
    """
    Stocke la cote dans raw_odds_vault (sans doublon si la cote n'a pas changé)
    et poste, si demandé, une remarque dans android_chat.
    Si `conn` est fourni, la connexion est réutilisée (pas de commit/close ici),
    ce qui évite l'erreur « database is locked ».
    """
    own_conn = conn is None
    if own_conn:
        init_db()
        conn = get_connection()
    cursor = conn.cursor()

    opp = get_opposite_selection(selection)
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    odds_value = float(odds_value)

    cursor.execute(
        """
        SELECT odds_value FROM raw_odds_vault
        WHERE match_id = ? AND market = ? AND selection = ? AND bookmaker = ?
        ORDER BY id DESC LIMIT 1
        """,
        (match_id, market, selection, bookmaker),
    )
    last = cursor.fetchone()
    inserted = not (last is not None and round(float(last["odds_value"]), 2) == round(odds_value, 2))

    if inserted:
        cursor.execute(
            """
            INSERT INTO raw_odds_vault (
                match_id, league_name, home_team, away_team,
                market, selection, opposite_selection, bookmaker, odds_value, recorded_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (match_id, league_name, home_team, away_team, market,
             selection, opp, bookmaker, odds_value, now_str),
        )

    cursor.execute(
        """
        SELECT COUNT(*) AS cnt FROM raw_odds_vault
        WHERE selection = ? AND ROUND(odds_value, 2) = ROUND(?, 2)
        """,
        (selection, odds_value),
    )
    same_count = cursor.fetchone()["cnt"]

    remark = None
    if inserted and post_remark:
        remark = (
            f"[Remarque Android] Cote {odds_value:.2f} stockée sur {home_team} vs {away_team} "
            f"({market} : {selection} | opposition : {opp} | {bookmaker}). "
            f"Répétition observée : {same_count}x. Dis-moi ce qu'il faut ajouter pour affiner cette mémoire."
        )
        cursor.execute(
            "INSERT INTO android_chat (user_message, android_reply) VALUES (?, ?)",
            ("[REMARQUE_STOCKAGE]", remark),
        )

    if own_conn:
        conn.commit()
        conn.close()
    return {"same_count": same_count, "remark": remark, "inserted": inserted}


def find_similar_memory(selection: str, odds: float, tolerance: float = 0.12, conn=None) -> dict:
    own_conn = conn is None
    if own_conn:
        init_db()
        conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        SELECT match_name, league_name, selection, odds, bookmaker, context_note
        FROM odds_memory
        WHERE outcome = 'WIN' AND selection = ? AND ABS(odds - ?) <= ?
        ORDER BY odds DESC, id DESC
        LIMIT 5
        """,
        (selection, odds, tolerance),
    )
    wins = [dict(r) for r in cursor.fetchall()]

    cursor.execute(
        """
        SELECT match_name, league_name, selection, odds, bookmaker, context_note
        FROM odds_memory
        WHERE outcome = 'LOSS' AND selection = ? AND ABS(odds - ?) <= ?
        ORDER BY id DESC
        LIMIT 5
        """,
        (selection, odds, tolerance),
    )
    losses = [dict(r) for r in cursor.fetchall()]

    if own_conn:
        conn.close()
    return {"wins": wins, "losses": losses}


def record_match_result_memory(
    match_id: str,
    league_name: str,
    match_name: str,
    selection: str,
    odds: float,
    bookmaker: str,
    won: bool,
    final_score: str,
) -> None:
    init_db()
    conn = get_connection()
    cursor = conn.cursor()

    outcome = "WIN" if won else "LOSS"
    weight = 3 if won else 2
    note = (
        f"Cote gagnante {odds:.2f} sur {selection} ({match_name}, score {final_score})"
        if won
        else f"Cote perdante {odds:.2f} sur même pronostic {selection} ({match_name}, score {final_score})"
    )

    cursor.execute(
        """
        INSERT OR REPLACE INTO odds_memory (
            match_id, league_name, match_name, selection, odds, bookmaker, outcome, weight, context_note
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (match_id, league_name, match_name, selection, odds, bookmaker, outcome, weight, note),
    )
    conn.commit()
    conn.close()


def answer_android_chat(user_message: str) -> str:
    init_db()
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) AS cnt FROM raw_odds_vault")
    vault_cnt = cursor.fetchone()["cnt"]

    cursor.execute("SELECT COUNT(*) AS cnt FROM odds_memory WHERE outcome = 'WIN'")
    win_cnt = cursor.fetchone()["cnt"]

    cursor.execute("SELECT COUNT(*) AS cnt FROM odds_memory WHERE outcome = 'LOSS'")
    loss_cnt = cursor.fetchone()["cnt"]

    msg = user_message.lower()
    if "perd" in msg or "erreur" in msg or "simil" in msg:
        cursor.execute(
            "SELECT match_name, selection, odds FROM odds_memory WHERE outcome = 'LOSS' ORDER BY id DESC LIMIT 3"
        )
        rows = [f"{r['match_name']} ({r['selection']} @ {float(r['odds']):.2f})" for r in cursor.fetchall()]
        reply = (
            f"Android : J'ai {loss_cnt} cote(s) perdante(s) en mémoire"
            + (f" — récentes : {' ; '.join(rows)}." if rows else ".")
            + " Je surveille les similitudes sur le même pronostic."
        )
    elif "gagn" in msg or "cote" in msg or "stock" in msg:
        cursor.execute(
            "SELECT match_name, selection, odds FROM odds_memory WHERE outcome = 'WIN' ORDER BY odds DESC LIMIT 3"
        )
        rows = [f"{r['match_name']} ({r['selection']} @ {float(r['odds']):.2f})" for r in cursor.fetchall()]
        reply = (
            f"Android : {vault_cnt} cote(s) dans le coffre de stockage et {win_cnt} gagnant(s) validé(s)"
            + (f" — références : {' ; '.join(rows)}." if rows else ".")
        )
    else:
        reply = (
            f"Android UNO PRONOSTIC : {vault_cnt} cotes stockées, {win_cnt} gagnant(s), {loss_cnt} perdant(s). "
            "Dis-moi ce que tu veux ajouter comme règle ou critère d'analyse."
        )

    cursor.execute(
        "INSERT INTO android_chat (user_message, android_reply) VALUES (?, ?)",
        (user_message, reply),
    )
    conn.commit()
    conn.close()
    return reply
