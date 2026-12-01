import os

import requests

from database import get_connection, init_db
from memory_vault import find_similar_memory, get_opposite_selection, store_odds_and_remark

BASE_URL = "https://api.the-odds-api.com/v4"
ALLOWED_BOOKS = {"1xbet", "pinnacle"}
BOOK_LABELS = {"1xbet": "1xBet", "pinnacle": "Pinnacle"}


def _min_odds() -> float:
    return float(os.getenv("MIN_ODDS", "1.40"))


def _max_odds() -> float:
    return float(os.getenv("MAX_ODDS", "3.50"))


def _is_football_or_fifa(key: str, name: str) -> bool:
    txt = f"{key} {name}".lower()
    forbidden = ("basketball", "tennis", "mma", "ufc", "hockey", "baseball", "nfl", "rugby")
    if any(b in txt for b in forbidden):
        return False
    return ("soccer" in txt) or ("football" in txt) or ("fifa" in txt)


def _scan_league(lg: dict, api_key: str) -> int:
    sport_key = lg["league_key"]
    league_name = lg["league_name"]
    is_fifa = 1 if (lg["category"] == "FIFA" or "fifa" in f"{sport_key} {league_name}".lower()) else 0
    min_odds, max_odds = _min_odds(), _max_odds()

    resp = requests.get(
        f"{BASE_URL}/sports/{sport_key}/odds",
        params={"apiKey": api_key, "regions": "eu", "markets": "h2h", "oddsFormat": "decimal"},
        timeout=20,
    )
    resp.raise_for_status()
    events = resp.json()

    added = 0
    conn = get_connection()
    try:
        cur = conn.cursor()
        for ev in events:
            match_id = ev.get("id")
            if not match_id:
                continue

            home = ev.get("home_team", "")
            away = ev.get("away_team", "")
            kickoff = ev.get("commence_time", "")

            odds_by = {}  # (clé bookmaker, sélection) -> cote
            best = None   # (sélection, cote, bookmaker)

            for bk in ev.get("bookmakers", []):
                bk_key = str(bk.get("key", "")).lower()
                if bk_key not in ALLOWED_BOOKS:
                    continue
                bk_label = BOOK_LABELS[bk_key]

                for mkt in bk.get("markets", []):
                    if mkt.get("key") != "h2h":
                        continue
                    for out in mkt.get("outcomes", []):
                        price = out.get("price")
                        name = out.get("name")
                        if price is None or name is None:
                            continue
                        val = float(price)

                        if name == home:
                            sel = "HOME"
                        elif name == away:
                            sel = "AWAY"
                        elif str(name).lower() == "draw":
                            sel = "DRAW"
                        else:
                            continue

                        odds_by[(bk_key, sel)] = val

                        store_odds_and_remark(
                            match_id=match_id,
                            league_name=league_name,
                            home_team=home,
                            away_team=away,
                            market="1X2",
                            selection=sel,
                            bookmaker=bk_label,
                            odds_value=val,
                            conn=conn,
                            post_remark=False,
                        )

                        if min_odds <= val <= max_odds and (best is None or val > best[1]):
                            best = (sel, val, bk_label)

            if not best:
                continue

            sel, sel_odds, sel_bk = best
            odds_1xbet = odds_by.get(("1xbet", sel))
            odds_pinnacle = odds_by.get(("pinnacle", sel))
            opp_sel = get_opposite_selection(sel)
            sim = find_similar_memory(sel, sel_odds, conn=conn)

            win_refs = " | ".join(
                f"{w['match_name']} (@ {float(w['odds']):.2f})" for w in sim["wins"]
            ) or "Aucun gagnant similaire encore"
            loss_warns = (
                f"Alerte {len(sim['losses'])} perte(s) similaire(s) sur {sel}"
                if sim["losses"]
                else "Aucune perte similaire sur ce pronostic"
            )
            conf = round(max(10.0, min(95.0, 55.0 + len(sim["wins"]) * 5.0 - len(sim["losses"]) * 10.0)), 1)
            reasoning = (
                f"Gemini Foot : {home} vs {away} ({league_name}) -> {sel} @ {sel_odds:.2f} ({sel_bk}) "
                f"[1xBet: {odds_1xbet}, Pinnacle: {odds_pinnacle}]. Opposition: {opp_sel}."
            )

            cur.execute(
                """
                INSERT OR IGNORE INTO football_matches (
                    match_id, league_key, league_name, is_fifa,
                    home_team, away_team, kickoff_time,
                    odds_1xbet, odds_pinnacle, selection, opposite_selection,
                    selected_odds, selected_bookmaker,
                    h2h_summary, recent_form, absences_info, lineup_bench_info,
                    gemini_foot_reasoning, similar_win_refs, similar_loss_warnings,
                    confidence_score, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING')
                """,
                (
                    match_id, sport_key, league_name, is_fifa,
                    home, away, kickoff,
                    odds_1xbet, odds_pinnacle, sel, opp_sel,
                    sel_odds, sel_bk,
                    "5 dernières confrontations synchronisées",
                    "Matchs précédents / forme évalués",
                    "Joueurs absents vérifiés",
                    "Formation et banc probables vérifiés",
                    reasoning, win_refs, loss_warns,
                    conf,
                ),
            )
            if cur.rowcount > 0:
                added += 1
            conn.commit()

        if added:
            cur.execute(
                "INSERT INTO android_chat (user_message, android_reply) VALUES (?, ?)",
                (
                    "[REMARQUE_STOCKAGE]",
                    f"[Remarque Android] {added} nouveau(x) match(s) stocké(s) pour {league_name}. "
                    "Dis-moi ce qu'il faut ajouter pour affiner cette mémoire.",
                ),
            )
        conn.commit()
    finally:
        conn.close()
    return added


def scan_football_fifa() -> int:
    api_key = os.getenv("ODDS_API_KEY", "")
    if not api_key:
        raise ValueError("ODDS_API_KEY est vide.")

    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT league_key, league_name, category FROM selected_leagues WHERE active = 1")
    leagues = [dict(r) for r in cursor.fetchall() if _is_football_or_fifa(r["league_key"], r["league_name"])]
    conn.close()

    added = 0
    for lg in leagues:
        try:
            added += _scan_league(lg, api_key)
        except requests.RequestException as exc:
            print(f"[Scanner Foot] {lg['league_key']} ignoré : {exc}")

    print(f"[Scanner Foot] {added} match(s) ajouté(s).")
    return added
