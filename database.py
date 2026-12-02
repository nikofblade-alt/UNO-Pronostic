import os
import sqlite3



def _safe_path(env_name: str, default: str) -> str:
    """Crée le dossier si besoin ; si impossible (ex. /data sans volume), retombe sur un fichier local."""
    path = os.getenv(env_name, default)
    folder = os.path.dirname(path)
    if folder:
        try:
            os.makedirs(folder, exist_ok=True)
            if not os.access(folder, os.W_OK):
                raise OSError("dossier non inscriptible")
        except OSError:
            print(f"[Attention] {env_name}={path} inutilisable (volume absent ?) -> utilisation de {default}")
            return default
    return path


DB_PATH = _safe_path("DB_PATH", "uno_pronostic.db")


def get_export_path() -> str:
    return _safe_path("EXPORT_PATH", "data.json")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    return conn


def init_db() -> None:
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS selected_leagues (
            league_key TEXT PRIMARY KEY,
            league_name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'FOOTBALL',
            active INTEGER NOT NULL DEFAULT 1
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS football_matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT UNIQUE NOT NULL,
            league_key TEXT NOT NULL,
            league_name TEXT NOT NULL,
            is_fifa INTEGER NOT NULL DEFAULT 0,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            kickoff_time TEXT NOT NULL,
            odds_1xbet REAL,
            odds_pinnacle REAL,
            selection TEXT NOT NULL,
            opposite_selection TEXT NOT NULL,
            selected_odds REAL NOT NULL,
            selected_bookmaker TEXT NOT NULL,
            h2h_summary TEXT,
            recent_form TEXT,
            absences_info TEXT,
            lineup_bench_info TEXT,
            gemini_foot_reasoning TEXT,
            similar_win_refs TEXT,
            similar_loss_warnings TEXT,
            confidence_score REAL DEFAULT 50.0,
            status TEXT DEFAULT 'PENDING' CHECK (status IN ('PENDING', 'WON', 'LOST', 'VOID')),
            final_score TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            settled_at TIMESTAMP,
            tracked INTEGER NOT NULL DEFAULT 0,
            source TEXT NOT NULL DEFAULT 'API',
            odds_json TEXT
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_odds_vault (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT NOT NULL,
            league_name TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            market TEXT NOT NULL,
            selection TEXT NOT NULL,
            opposite_selection TEXT NOT NULL,
            bookmaker TEXT NOT NULL,
            odds_value REAL NOT NULL,
            recorded_at TEXT NOT NULL
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS odds_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT UNIQUE NOT NULL,
            league_name TEXT NOT NULL,
            match_name TEXT NOT NULL,
            selection TEXT NOT NULL,
            odds REAL NOT NULL,
            bookmaker TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK (outcome IN ('WIN', 'LOSS')),
            weight INTEGER NOT NULL DEFAULT 1,
            context_note TEXT NOT NULL,
            recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS android_chat (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_message TEXT NOT NULL,
            android_reply TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS exact_score_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT NOT NULL,
            league_name TEXT NOT NULL,
            home_team TEXT NOT NULL,
            away_team TEXT NOT NULL,
            exact_score TEXT NOT NULL,
            score_pattern TEXT NOT NULL,
            repeated_odds_chain TEXT NOT NULL,
            analysis_1x1 TEXT NOT NULL,
            over_under_context TEXT NOT NULL,
            btts_context TEXT NOT NULL,
            next_goal_context TEXT NOT NULL,
            h2h_context TEXT NOT NULL,
            standings_context TEXT NOT NULL,
            formation_context TEXT NOT NULL,
            next_match_context TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS exact_score_intelligence (
            exact_score TEXT PRIMARY KEY,
            repeat_count INTEGER NOT NULL DEFAULT 1,
            top_repeated_odds TEXT NOT NULL,
            dominant_signals TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # Migration : anciennes bases sans les nouvelles colonnes
    existing = {r["name"] for r in cursor.execute("PRAGMA table_info(football_matches)").fetchall()}
    for col, ddl in (
        ("tracked", "INTEGER NOT NULL DEFAULT 0"),
        ("source", "TEXT NOT NULL DEFAULT 'API'"),
        ("odds_json", "TEXT"),
    ):
        if col not in existing:
            cursor.execute(f"ALTER TABLE football_matches ADD COLUMN {col} {ddl}")

    default_leagues = [
        ("soccer_fifa_world_cup", "FIFA World Cup / Compétitions FIFA", "FIFA", 1),
        ("soccer_epl", "Premier League", "CLUB", 1),
        ("soccer_france_ligue_one", "Ligue 1", "CLUB", 1),
        ("soccer_spain_la_liga", "La Liga", "CLUB", 0),
        ("soccer_italy_serie_a", "Serie A", "CLUB", 0),
        ("soccer_germany_bundesliga", "Bundesliga", "CLUB", 0),
        ("soccer_uefa_champs_league", "UEFA Champions League", "CLUB", 1),
    ]
    cursor.executemany(
        """
        INSERT OR IGNORE INTO selected_leagues (league_key, league_name, category, active)
        VALUES (?, ?, ?, ?)
        """,
        default_leagues,
    )

    conn.commit()
    conn.close()


if __name__ == "__main__":
    init_db()
    print(f"Base UNO PRONOSTIC initialisée : {DB_PATH}")
