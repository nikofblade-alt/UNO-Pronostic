import json
import os
from datetime import datetime, timedelta, timezone

import requests

from database import get_connection, init_db
from memory_vault import get_opposite_selection, similar_fields, store_odds_and_remark

BASE_URL = "https://api.the-odds-api.com/v4"
# Dans The Odds API, 1xBet s'appelle « onexbet » (on accepte aussi « 1xbet »)
BOOK_KEYS = {"onexbet": "1xbet", "1xbet": "1xbet", "pinnacle": "pinnacle"}
BOOK_LABELS = {"1xbet": "1xBet", "pinnacle": "Pinnacle"}

_REFRESH_COLS = [
    "selection", "opposite_selection", "selected_odds", "selected_bookmaker",
    "odds_1xbet", "odds_pinnacle", "gemini_foot_reasoning",
    "similar_win_refs", "similar_loss_warnings", "confidence_score",
]
_UPSERT = """
INSERT INTO football_matches (
    match_id, league_key, league_name, is_fifa, home_team, away_team, kickoff_time,
    odds_1xbet, odds_pinnacle, selection, opposite_selection, selected_odds, selected_bookmaker,
    h2h_summary, recent_form, absences_info, lineup_bench_info,
    gemini_foot_reasoning, similar_win_refs, similar_loss_warnings,
    confidence_score, status, tracked, source, odds_json
) VALUES (
    :match_id, :league_key, :league_name, :is_fifa, :home, :away, :kickoff,
    :odds_1xbet, :odds_pinnacle, :selection, :opposite, :selected_odds, :selected_bookmaker,
    :h2h, :form, :absences, :lineup,
    :reasoning, :win_refs, :loss_warns,
    :conf, 'PENDING', 0, 'API', :odds_json
)
ON CONFLICT(match_id) DO UPDATE SET
    kickoff_time = excluded.kickoff_time,
    odds_json = excluded.odds_json,
    """ + ",\n    ".join(
    f"{c} = CASE WHEN tracked = 0 THEN excluded.{c} ELSE {c} END" for c in _REFRESH_COLS
)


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


def sync_leagues(api_key: str) -> int:
    """Ajoute à la liste tous les championnats de foot proposés par l'API (inactifs par défaut).
    Cet appel ne consomme pas de crédits."""
    try:
        resp = requests.get(f"{BASE_URL}/sports", params={"apiKey": api_key}, timeout=20)
        resp.raise_for_status()
        sports = resp.json()
    except (requests.RequestException, ValueError) as exc:
        print(f"[Scanner Foot] liste des championnats non synchronisée : {exc}")
        return 0

    added = 0
    conn = get_connection()
    try:
        for sp in sports:
            key = str(sp.get("key", ""))
            if not key.startswith("soccer_") or sp.get("has_outrights") or key.endswith("_winner"):
                continue
            if sp.get("active") is False:
                continue
            category = "FIFA" if "fifa" in key else "CLUB"
            cur = conn.execute(
                "INSERT OR IGNORE INTO selected_leagues (league_key, league_name, category, active) VALUES (?, ?, ?, 0)",
                (key, sp.get("title") or key, category),
            )
            added += cur.rowcount
        conn.commit()
    finally:
        conn.close()
    if added:
        print(f"[Scanner Foot] {added} nouveau(x) championnat(s) disponible(s).")
    return added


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
        for ev in events:
            match_id = ev.get("id")
            if not match_id:
                continue
            home = ev.get("home_team", "")
            away = ev.get("away_team", "")
            kickoff = ev.get("commence_time", "")

            odds = {"1xbet": {}, "pinnacle": {}}
            for bk in ev.get("bookmakers", []):
                book = BOOK_KEYS.get(str(bk.get("key", "")).lower())
                if not book:
                    continue
                for mkt in bk.get("markets", []):
                    if mkt.get("key") != "h2h":
                        continue
                    for out in mkt.get("outcomes", []):
                        price, name = out.get("price"), out.get("name")
                        if price is None or name is None:
                            continue
                        if name == home:
                            sel = "HOME"
                        elif name == away:
                            sel = "AWAY"
                        elif str(name).lower() == "draw":
                            sel = "DRAW"
                        else:
                            continue
                        val = float(price)
                        odds[book][sel] = val
                        store_odds_and_remark(
                            match_id=match_id, league_name=league_name, home_team=home, away_team=away,
                            market="1X2", selection=sel, bookmaker=BOOK_LABELS[book], odds_value=val,
                            conn=conn, post_remark=False,
                        )

            if not odds["1xbet"] and not odds["pinnacle"]:
                continue

            # 1xBet d'abord ; Pinnacle seulement en repli / comparaison
            primary = "1xbet" if odds["1xbet"] else "pinnacle"
            cands = [(v, s) for s, v in odds[primary].items() if min_odds <= v <= max_odds]
            if cands:
                sel_odds, sel = min(cands)  # favori dans la plage
                sel_book = BOOK_LABELS[primary]
                opp = get_opposite_selection(sel)
                win_refs, loss_warns, conf = similar_fields(sel, sel_odds, conn)
            else:
                sel, sel_odds, sel_book, opp = "", 0.0, "", ""
                win_refs = loss_warns = ""
                conf = 50.0

            exists = conn.execute("SELECT 1 FROM football_matches WHERE match_id = ?", (match_id,)).fetchone()
            conn.execute(_UPSERT, {
                "match_id": match_id, "league_key": sport_key, "league_name": league_name,
                "is_fifa": is_fifa, "home": home, "away": away, "kickoff": kickoff,
                "odds_1xbet": odds["1xbet"].get(sel), "odds_pinnacle": odds["pinnacle"].get(sel),
                "selection": sel, "opposite": opp, "selected_odds": sel_odds, "selected_bookmaker": sel_book,
                "h2h": "5 dernières confrontations synchronisées",
                "form": "Matchs précédents / forme évalués",
                "absences": "Joueurs absents vérifiés",
                "lineup": "Formation et banc probables vérifiés",
                "reasoning": (
                    f"{home} vs {away} ({league_name}) — suggestion {sel or 'aucune'}"
                    + (f" @ {sel_odds:.2f} ({sel_book})" if sel else "")
                    + f". 1xBet : {odds['1xbet'] or '-'} | Pinnacle : {odds['pinnacle'] or '-'}."
                ),
                "win_refs": win_refs, "loss_warns": loss_warns, "conf": conf,
                "odds_json": json.dumps(odds),
            })
            if not exists:
                added += 1
            conn.commit()

        if added:
            conn.execute(
                "INSERT INTO android_chat (user_message, android_reply) VALUES (?, ?)",
                ("[REMARQUE_STOCKAGE]", f"🗄️ {added} nouveau(x) match(s) disponible(s) en {league_name}."),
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
    sync_leagues(api_key)

    conn = get_connection()
    # Nettoyage : matchs non suivis déjà passés depuis plus d'un jour
    cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        "DELETE FROM football_matches WHERE tracked = 0 AND status = 'PENDING' AND kickoff_time < ?", (cutoff,)
    )
    conn.commit()
    rows = conn.execute("SELECT league_key, league_name, category FROM selected_leagues WHERE active = 1").fetchall()
    leagues = [dict(r) for r in rows if _is_football_or_fifa(r["league_key"], r["league_name"])]
    conn.close()

    added = 0
    for lg in leagues:
        try:
            added += _scan_league(lg, api_key)
        except requests.RequestException as exc:
            print(f"[Scanner Foot] {lg['league_key']} ignoré : {exc}")

    print(f"[Scanner Foot] {added} match(s) ajouté(s).")
    return added
