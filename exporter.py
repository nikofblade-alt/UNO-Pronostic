import json
import os
from datetime import datetime, timedelta, timezone

from database import get_connection, get_export_path, init_db
from exact_scores_module import list_repeated_exact_scores

_COLS = """match_id, league_key, league_name, home_team, away_team, kickoff_time,
           selection, opposite_selection, selected_odds, selected_bookmaker,
           similar_win_refs, similar_loss_warnings, confidence_score,
           status, final_score, tracked, source, odds_json"""


def _row(r) -> dict:
    d = dict(r)
    try:
        d["odds"] = json.loads(d.pop("odds_json") or "{}")
    except ValueError:
        d["odds"] = {}
    return d


def export_all(path: str = "") -> str:
    """Écrit data.json (lu par index.html)."""
    path = path or get_export_path()
    init_db()
    conn = get_connection()
    cur = conn.cursor()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")

    cur.execute("SELECT league_key, league_name, category, active FROM selected_leagues ORDER BY active DESC, league_name")
    leagues = [dict(r) for r in cur.fetchall()]

    cur.execute(f"SELECT {_COLS} FROM football_matches WHERE tracked = 1 ORDER BY id DESC LIMIT 150")
    matches = [_row(r) for r in cur.fetchall()]
    cur.execute(
        f"""SELECT {_COLS} FROM football_matches
            WHERE tracked = 0 AND status = 'PENDING' AND kickoff_time >= ?
            ORDER BY kickoff_time LIMIT 400""",
        (cutoff,),
    )
    matches += [_row(r) for r in cur.fetchall()]

    def count(sql):
        return cur.execute(sql).fetchone()[0]

    won = count("SELECT COUNT(*) FROM football_matches WHERE tracked = 1 AND status = 'WON'")
    lost = count("SELECT COUNT(*) FROM football_matches WHERE tracked = 1 AND status = 'LOST'")
    stats = {
        "available": count(f"SELECT COUNT(*) FROM football_matches WHERE tracked = 0 AND status = 'PENDING' AND kickoff_time >= '{cutoff}'"),
        "pending": count("SELECT COUNT(*) FROM football_matches WHERE tracked = 1 AND status = 'PENDING'"),
        "won": won,
        "lost": lost,
        "rate": round(100 * won / (won + lost)) if (won + lost) else 0,
        "active_leagues": sum(1 for l in leagues if l["active"]),
    }

    cur.execute("SELECT user_message, android_reply FROM android_chat ORDER BY id DESC LIMIT 50")
    chat = [dict(r) for r in cur.fetchall()][::-1]
    conn.close()

    data = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stats": stats,
        "leagues": leagues,
        "matches": matches,
        "exact_scores": list_repeated_exact_scores(),
        "chat": chat,
    }

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)
    return path


if __name__ == "__main__":
    print(f"Export écrit : {export_all()}")
