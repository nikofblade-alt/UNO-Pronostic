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


def similar_fields(selection: str, odds: float, conn=None):
    """Renvoie (gagnants similaires, alerte pertes, score de confiance)."""
    sim = find_similar_memory(selection, odds, conn=conn)
    win_refs = " | ".join(
        f"{w['match_name']} (@ {float(w['odds']):.2f})" for w in sim["wins"]
    ) or "Aucun gagnant similaire encore"
    loss_warns = (
        f"Alerte {len(sim['losses'])} perte(s) similaire(s) sur {selection}"
        if sim["losses"]
        else "Aucune perte similaire sur ce pronostic"
    )
    conf = round(max(10.0, min(95.0, 55.0 + len(sim["wins"]) * 5.0 - len(sim["losses"]) * 10.0)), 1)
    return win_refs, loss_warns, conf


SEL_LABELS = {
    "HOME": "1", "DRAW": "N", "AWAY": "2",
    "OVER_2.5": "+2.5 buts", "UNDER_2.5": "-2.5 buts",
    "OVER_1.5": "+1.5 buts", "UNDER_1.5": "-1.5 buts",
    "BTTS_YES": "BTTS oui", "BTTS_NO": "BTTS non",
}


def _lbl(sel: str) -> str:
    return SEL_LABELS.get(sel, sel)


def answer_android_chat(user_message: str) -> str:
    init_db()
    conn = get_connection()
    cur = conn.cursor()
    msg = user_message.lower()

    def one(sql, args=()):
        return cur.execute(sql, args).fetchone()[0]

    vault = one("SELECT COUNT(*) FROM raw_odds_vault")
    won = one("SELECT COUNT(*) FROM football_matches WHERE tracked = 1 AND status = 'WON'")
    lost = one("SELECT COUNT(*) FROM football_matches WHERE tracked = 1 AND status = 'LOST'")
    pending = one("SELECT COUNT(*) FROM football_matches WHERE tracked = 1 AND status = 'PENDING'")
    total_done = won + lost
    rate = round(100 * won / total_done) if total_done else 0

    def bilan() -> str:
        if won + lost + pending == 0:
            tip = "Va dans « Matchs » et touche une cote 1xBet pour suivre ton premier match."
        elif pending:
            tip = f"{pending} match(s) attendent un résultat."
        else:
            tip = "Choisis d'autres matchs à suivre dans « Matchs »."
        return (
            "📊 Bilan UNO PRONOSTIC\n\n"
            f"• Matchs suivis en attente : {pending}\n"
            f"• Gagnés : {won}  |  Perdus : {lost}  |  Réussite : {rate}%\n"
            f"• Cotes stockées : {vault}\n\n"
            f"💡 {tip}"
        )

    if any(k in msg for k in ("aide", "help", "commande")):
        reply = (
            "🤖 Ce que je sais faire\n\n"
            "• « bilan » : résumé de tes résultats\n"
            "• « gagnants » : derniers pronostics gagnés\n"
            "• « pertes » : dernières pertes et alertes\n"
            "• « suivis » : matchs que tu suis en ce moment\n"
            "• « scores » : scores exacts les plus répétés\n"
            "• « fifa » : bilan de tes matchs FIFA 1xBet\n"
            "• « cotes » : état du stockage des cotes"
        )
    elif any(k in msg for k in ("bilan", "stat", "résumé", "resume")):
        reply = bilan()
    elif any(k in msg for k in ("perd", "pert", "erreur", "simil")):
        rows = cur.execute(
            "SELECT match_name, selection, odds, bookmaker FROM odds_memory WHERE outcome = 'LOSS' ORDER BY id DESC LIMIT 5"
        ).fetchall()
        lines = "\n".join(f"• {r['match_name']} — {_lbl(r['selection'])} @ {float(r['odds']):.2f} ({r['bookmaker']})" for r in rows)
        reply = "❌ Dernières pertes\n\n" + (lines or "Aucune perte enregistrée pour l'instant.") + \
            "\n\n💡 Je te préviens quand un nouveau choix ressemble à une perte passée."
    elif "gagn" in msg:
        rows = cur.execute(
            "SELECT match_name, selection, odds, bookmaker FROM odds_memory WHERE outcome = 'WIN' ORDER BY id DESC LIMIT 5"
        ).fetchall()
        lines = "\n".join(f"• {r['match_name']} — {_lbl(r['selection'])} @ {float(r['odds']):.2f} ({r['bookmaker']})" for r in rows)
        reply = "✅ Derniers gagnants\n\n" + (lines or "Aucun gagnant validé pour l'instant.")
    elif any(k in msg for k in ("suivi", "suivre", "mes match")):
        rows = cur.execute(
            """SELECT home_team, away_team, selection, selected_odds, selected_bookmaker
               FROM football_matches WHERE tracked = 1 AND status = 'PENDING' ORDER BY kickoff_time LIMIT 8"""
        ).fetchall()
        lines = "\n".join(
            f"• {r['home_team']} vs {r['away_team']} — {_lbl(r['selection'])} @ {float(r['selected_odds']):.2f} ({r['selected_bookmaker']})"
            for r in rows
        )
        reply = f"⭐ Matchs suivis en attente ({pending})\n\n" + (lines or "Aucun match suivi. Va dans « Matchs » pour en choisir.")
    elif "score" in msg:
        rows = cur.execute(
            "SELECT exact_score, repeat_count FROM exact_score_intelligence ORDER BY repeat_count DESC, exact_score LIMIT 5"
        ).fetchall()
        lines = "\n".join(f"• {r['exact_score']} — répété {r['repeat_count']}x" for r in rows)
        reply = "🎯 Scores exacts les plus répétés\n\n" + (lines or "Aucun score exact enregistré pour l'instant.")
    elif any(k in msg for k in ("fifa", "virtuel", "1xbet")):
        fw = one("SELECT COUNT(*) FROM football_matches WHERE source = 'MANUAL' AND status = 'WON'")
        fl = one("SELECT COUNT(*) FROM football_matches WHERE source = 'MANUAL' AND status = 'LOST'")
        fp = one("SELECT COUNT(*) FROM football_matches WHERE source = 'MANUAL' AND status = 'PENDING'")
        reply = (
            "🎮 FIFA 1xBet (saisie manuelle)\n\n"
            f"• En attente : {fp}\n• Gagnés : {fw}  |  Perdus : {fl}\n\n"
            "💡 Ajoute un match dans l'onglet « FIFA », puis saisis le score à la fin."
        )
    elif any(k in msg for k in ("cote", "stock", "coffre")):
        mem_w = one("SELECT COUNT(*) FROM odds_memory WHERE outcome = 'WIN'")
        mem_l = one("SELECT COUNT(*) FROM odds_memory WHERE outcome = 'LOSS'")
        reply = (
            "🗄️ Stockage des cotes\n\n"
            f"• Cotes enregistrées : {vault}\n"
            f"• Gagnants validés : {mem_w}\n"
            f"• Pertes validées : {mem_l}"
        )
    else:
        reply = bilan() + "\n\nÉcris « aide » pour voir toutes les commandes."

    cur.execute("INSERT INTO android_chat (user_message, android_reply) VALUES (?, ?)", (user_message, reply))
    conn.commit()
    conn.close()
    return reply
