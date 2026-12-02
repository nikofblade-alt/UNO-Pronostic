from database import get_connection
from exact_scores_module import record_exact_score_cycle
from memory_vault import record_match_result_memory


def evaluate_selection(sel: str, home_s: int, away_s: int) -> bool:
    total = home_s + away_s
    rules = {
        "HOME": home_s > away_s,
        "AWAY": away_s > home_s,
        "DRAW": home_s == away_s,
        "OVER_2.5": total >= 3,
        "UNDER_2.5": total <= 2,
        "OVER_1.5": total >= 2,
        "UNDER_1.5": total <= 1,
        "BTTS_YES": home_s > 0 and away_s > 0,
        "BTTS_NO": home_s == 0 or away_s == 0,
    }
    return bool(rules.get(sel, False))


def settle_match(info: dict, home_s: int, away_s: int) -> bool:
    """Clôture un match suivi : statut, mémoire des cotes, scores exacts."""
    mid = info["match_id"]
    sel = info["selection"]
    odds_val = float(info["selected_odds"])
    bk_val = info["selected_bookmaker"]
    lg_name = info["league_name"]
    h_team = info["home_team"]
    a_team = info["away_team"]

    won = evaluate_selection(sel, home_s, away_s)
    status = "WON" if won else "LOST"
    exact_score = f"{home_s}-{away_s}"
    ou_ctx = "OVER 2.5" if home_s + away_s >= 3 else "UNDER 2.5"
    btts_ctx = "BTTS YES" if (home_s > 0 and away_s > 0) else "BTTS NO"
    x1x1_ctx = "1x1 validé" if exact_score == "1-1" else f"Score {exact_score}"

    # Commit AVANT d'appeler les autres modules (sinon « database is locked »)
    conn = get_connection()
    try:
        conn.execute(
            "UPDATE football_matches SET status = ?, final_score = ?, settled_at = CURRENT_TIMESTAMP WHERE match_id = ?",
            (status, exact_score, mid),
        )
        conn.commit()
    finally:
        conn.close()

    record_match_result_memory(
        match_id=mid, league_name=lg_name, match_name=f"{h_team} vs {a_team}",
        selection=sel, odds=odds_val, bookmaker=bk_val, won=won, final_score=exact_score,
    )
    record_exact_score_cycle(
        match_id=mid, league_name=lg_name, home_team=h_team, away_team=a_team,
        exact_score=exact_score,
        repeated_odds_chain=f"{sel} @ {odds_val:.2f} ({bk_val})",
        analysis_1x1=x1x1_ctx, over_under_context=ou_ctx, btts_context=btts_ctx,
    )
    return won
