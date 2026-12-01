from database import get_connection, init_db


def record_exact_score_cycle(
    match_id: str,
    league_name: str,
    home_team: str,
    away_team: str,
    exact_score: str,
    repeated_odds_chain: str,
    analysis_1x1: str = "Équilibre 1x1 évalué",
    over_under_context: str = "Under/Over buts analysé",
    btts_context: str = "BTTS analysé",
    next_goal_context: str = "Prochain but évalué",
    h2h_context: str = "Confrontations précédentes vérifiées",
    standings_context: str = "Classement pris en compte",
    formation_context: str = "Formation tactique analysée",
    next_match_context: str = "Match suivant / rotation vérifiée",
) -> dict:
    """
    Récolte un score exact et les cotes répétées jusqu'à ce score,
    puis met à jour le classement des scores exacts les plus répétés.
    """
    init_db()
    conn = get_connection()
    cursor = conn.cursor()

    score_pattern = (
        f"Score={exact_score} | 1x1={analysis_1x1} | O/U={over_under_context} | "
        f"BTTS={btts_context} | ProchainBut={next_goal_context} | Ligue={league_name}"
    )

    cursor.execute(
        """
        INSERT INTO exact_score_records (
            match_id, league_name, home_team, away_team,
            exact_score, score_pattern, repeated_odds_chain,
            analysis_1x1, over_under_context, btts_context,
            next_goal_context, h2h_context, standings_context,
            formation_context, next_match_context
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            match_id, league_name, home_team, away_team,
            exact_score, score_pattern, repeated_odds_chain,
            analysis_1x1, over_under_context, btts_context,
            next_goal_context, h2h_context, standings_context,
            formation_context, next_match_context,
        ),
    )

    cursor.execute(
        "SELECT COUNT(*) AS cnt FROM exact_score_records WHERE exact_score = ?",
        (exact_score,),
    )
    repeat_count = cursor.fetchone()["cnt"]

    cursor.execute(
        """
        SELECT repeated_odds_chain
        FROM exact_score_records
        WHERE exact_score = ?
        ORDER BY id DESC
        LIMIT 5
        """,
        (exact_score,),
    )
    chains = [r["repeated_odds_chain"] for r in cursor.fetchall()]
    top_repeated_odds = " || ".join(chains)

    dominant_signals = (
        f"Championnat: {league_name} | 1x1: {analysis_1x1} | O/U: {over_under_context} | "
        f"BTTS: {btts_context} | Prochain but: {next_goal_context} | H2H: {h2h_context} | "
        f"Classement: {standings_context} | Formation: {formation_context} | "
        f"Match suivant: {next_match_context}"
    )

    cursor.execute(
        """
        INSERT INTO exact_score_intelligence (
            exact_score, repeat_count, top_repeated_odds, dominant_signals, updated_at
        )
        VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(exact_score) DO UPDATE SET
            repeat_count = excluded.repeat_count,
            top_repeated_odds = excluded.top_repeated_odds,
            dominant_signals = excluded.dominant_signals,
            updated_at = CURRENT_TIMESTAMP
        """,
        (exact_score, repeat_count, top_repeated_odds, dominant_signals),
    )

    conn.commit()
    conn.close()

    return {
        "exact_score": exact_score,
        "repeat_count": repeat_count,
        "top_repeated_odds": top_repeated_odds,
    }


def list_repeated_exact_scores(limit: int = 12) -> list:
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT exact_score, repeat_count, top_repeated_odds, dominant_signals
        FROM exact_score_intelligence
        ORDER BY repeat_count DESC, exact_score ASC
        LIMIT ?
        """,
        (limit,),
    )
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows
