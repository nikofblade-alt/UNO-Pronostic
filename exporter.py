import json
import os
from datetime import datetime

from database import get_connection, init_db
from exact_scores_module import list_repeated_exact_scores


def export_all(path: str = "") -> str:
    """Écrit data.json (lu par index.html)."""
    path = path or os.getenv("EXPORT_PATH", "data.json")
    init_db()
    conn = get_connection()
    cur = conn.cursor()

    cur.execute("SELECT league_key, league_name, category, active FROM selected_leagues ORDER BY category, league_name")
    leagues = [dict(r) for r in cur.fetchall()]

    cur.execute(
        """
        SELECT match_id, league_name, home_team, away_team, kickoff_time,
               selection, opposite_selection, selected_odds, selected_bookmaker,
               similar_win_refs, similar_loss_warnings, confidence_score,
               status, final_score
        FROM football_matches
        ORDER BY id DESC
        LIMIT 100
        """
    )
    matches = [dict(r) for r in cur.fetchall()]

    cur.execute("SELECT user_message, android_reply FROM android_chat ORDER BY id DESC LIMIT 50")
    chat = [dict(r) for r in cur.fetchall()][::-1]
    conn.close()

    data = {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "leagues": leagues,
        "matches": matches,
        "exact_scores": list_repeated_exact_scores(),
        "chat": chat,
    }

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    return path


if __name__ == "__main__":
    print(f"Export écrit : {export_all()}")
