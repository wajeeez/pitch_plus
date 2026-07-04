import json
import sqlite3
import time
import logging
import urllib.request
import os

DB_PATH = os.getenv("DB_PATH", "/data/pitchpulse.db")
API_URL = os.getenv("API_URL", "https://raw.githubusercontent.com/openfootball/worldcup.json/master/2026/worldcup.json")
SYNC_INTERVAL = int(os.getenv("SYNC_INTERVAL", "300"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] sync-service: %(message)s"
)
logger = logging.getLogger("sync-service")


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS teams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS groups_table (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            round TEXT,
            match_num INTEGER,
            date TEXT,
            time TEXT,
            team1_id INTEGER REFERENCES teams(id),
            team2_id INTEGER REFERENCES teams(id),
            score_ft_team1 INTEGER,
            score_ft_team2 INTEGER,
            score_ht_team1 INTEGER,
            score_ht_team2 INTEGER,
            score_et_team1 INTEGER,
            score_et_team2 INTEGER,
            score_p_team1 INTEGER,
            score_p_team2 INTEGER,
            goals_team1 TEXT,
            goals_team2 TEXT,
            group_id INTEGER REFERENCES groups_table(id),
            ground TEXT,
            played INTEGER DEFAULT 0
        );
    """)
    conn.commit()
    return conn


def fetch_data():
    logger.info("Fetching data from %s", API_URL)
    req = urllib.request.Request(API_URL, headers={"User-Agent": "PitchPulse/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sync(data, conn):
    c = conn.cursor()

    teams_seen = set()
    for match in data["matches"]:
        for key in ["team1", "team2"]:
            name = match[key]
            if name and name not in teams_seen:
                teams_seen.add(name)
                c.execute("INSERT OR IGNORE INTO teams (name) VALUES (?)", (name,))

    groups_seen = set()
    for match in data["matches"]:
        group = match.get("group")
        if group and group not in groups_seen:
            groups_seen.add(group)
            c.execute("INSERT OR IGNORE INTO groups_table (name) VALUES (?)", (group,))

    c.execute("DELETE FROM matches")
    for match in data["matches"]:
        score = match.get("score") or {}
        ft = score.get("ft") or [None, None]
        ht = score.get("ht") or [None, None]
        et = score.get("et") or [None, None]
        p = score.get("p") or [None, None]

        team1_name = match["team1"]
        team2_name = match["team2"]

        c.execute("SELECT id FROM teams WHERE name = ?", (team1_name,))
        team1_id = c.fetchone()[0]
        c.execute("SELECT id FROM teams WHERE name = ?", (team2_name,))
        team2_id = c.fetchone()[0]

        group_id = None
        if match.get("group"):
            c.execute("SELECT id FROM groups_table WHERE name = ?", (match["group"],))
            row = c.fetchone()
            if row:
                group_id = row[0]

        played = 1 if ft[0] is not None else 0

        c.execute("""
            INSERT INTO matches
                (round, match_num, date, time, team1_id, team2_id,
                 score_ft_team1, score_ft_team2, score_ht_team1, score_ht_team2,
                 score_et_team1, score_et_team2, score_p_team1, score_p_team2,
                 goals_team1, goals_team2, group_id, ground, played)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            match.get("round"), match.get("num"), match.get("date"), match.get("time"),
            team1_id, team2_id,
            ft[0], ft[1], ht[0], ht[1], et[0], et[1], p[0], p[1],
            json.dumps(match.get("goals1", [])),
            json.dumps(match.get("goals2", [])),
            group_id, match.get("ground"), played
        ))

    conn.commit()

    c.execute("SELECT COUNT(*) FROM matches")
    match_count = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM teams")
    team_count = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM groups_table")
    group_count = c.fetchone()[0]

    logger.info("Sync complete — matches: %d, teams: %d, groups: %d",
                match_count, team_count, group_count)


def main():
    logger.info("Starting sync-service (interval: %ds)", SYNC_INTERVAL)
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True) if os.path.dirname(DB_PATH) else None
    conn = init_db()
    logger.info("Database ready at %s", DB_PATH)

    while True:
        try:
            data = fetch_data()
            sync(data, conn)
        except Exception as e:
            logger.error("Sync failed: %s", e, exc_info=True)

        logger.info("Next sync in %ds...", SYNC_INTERVAL)
        time.sleep(SYNC_INTERVAL)


if __name__ == "__main__":
    main()