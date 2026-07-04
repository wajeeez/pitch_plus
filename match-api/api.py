import json
import sqlite3
import time
import logging
import random
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Query
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

DB_PATH = os.getenv("DB_PATH", "/data/pitchpulse.db")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] match-api: %(message)s"
)
logger = logging.getLogger("match-api")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


app = FastAPI(title="PitchPulse Match API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    duration_ms = (time.time() - start) * 1000
    logger.info("%s %s -> %d (%.1fms)",
                request.method, request.url.path, response.status_code, duration_ms)
    response.headers["X-Response-Time-Ms"] = str(round(duration_ms, 1))
    return response


def row_to_dict(row):
    d = dict(row)
    for field in ["goals_team1", "goals_team2"]:
        if field in d and isinstance(d[field], str):
            d[field] = json.loads(d[field])
    return d


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health")
async def health():
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------

@app.get("/teams")
async def get_teams():
    conn = get_db()
    rows = conn.execute("SELECT id, name FROM teams ORDER BY name").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------

@app.get("/groups")
async def get_groups():
    conn = get_db()
    rows = conn.execute("SELECT id, name FROM groups_table ORDER BY name").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Matches
# ---------------------------------------------------------------------------

@app.get("/matches")
async def get_matches(
    group: str = None,
    team: str = None,
    simulate_delay: int = Query(0, ge=0, le=5000)
):
    if simulate_delay > 0:
        time.sleep(simulate_delay / 1000.0)

    conn = get_db()
    query = """
        SELECT m.*, t1.name AS team1_name, t2.name AS team2_name, g.name AS group_name
        FROM matches m
        JOIN teams t1 ON m.team1_id = t1.id
        JOIN teams t2 ON m.team2_id = t2.id
        LEFT JOIN groups_table g ON m.group_id = g.id
    """
    params = []
    conditions = []

    if group:
        conditions.append("g.name = ?")
        params.append(group)
    if team:
        conditions.append("(t1.name = ? OR t2.name = ?)")
        params.extend([team, team])

    if conditions:
        query += " WHERE " + " AND ".join(conditions)

    query += " ORDER BY m.date, m.time"

    rows = conn.execute(query, params).fetchall()
    conn.close()
    return [row_to_dict(r) for r in rows]


@app.get("/matches/{match_id}")
async def get_match(match_id: int):
    conn = get_db()
    row = conn.execute("""
        SELECT m.*, t1.name AS team1_name, t2.name AS team2_name, g.name AS group_name
        FROM matches m
        JOIN teams t1 ON m.team1_id = t1.id
        JOIN teams t2 ON m.team2_id = t2.id
        LEFT JOIN groups_table g ON m.group_id = g.id
        WHERE m.id = ?
    """, (match_id,)).fetchone()
    conn.close()
    if not row:
        return JSONResponse(status_code=404, content={"error": "Match not found"})
    return row_to_dict(row)


# ---------------------------------------------------------------------------
# Standings
# ---------------------------------------------------------------------------

@app.get("/standings")
async def get_standings(simulate_delay: int = Query(0, ge=0, le=5000)):
    if simulate_delay > 0:
        time.sleep(simulate_delay / 1000.0)

    conn = get_db()
    rows = conn.execute("""
        SELECT m.*, t1.name AS team1_name, t2.name AS team2_name, g.name AS group_name
        FROM matches m
        JOIN teams t1 ON m.team1_id = t1.id
        JOIN teams t2 ON m.team2_id = t2.id
        JOIN groups_table g ON m.group_id = g.id
        WHERE m.played = 1
        ORDER BY g.name, m.date
    """).fetchall()
    conn.close()

    standings = {}
    for r in rows:
        r = dict(r)
        group = r["group_name"]
        if group not in standings:
            standings[group] = {}

        for team_key, my_score_key, their_score_key in [
            ("team1_name", "score_ft_team1", "score_ft_team2"),
            ("team2_name", "score_ft_team2", "score_ft_team1"),
        ]:
            team = r[team_key]
            gf = r[my_score_key] or 0
            ga = r[their_score_key] or 0

            if team not in standings[group]:
                standings[group][team] = {
                    "played": 0, "won": 0, "drawn": 0, "lost": 0,
                    "gf": 0, "ga": 0, "gd": 0, "points": 0
                }

            s = standings[group][team]
            s["played"] += 1
            s["gf"] += gf
            s["ga"] += ga
            s["gd"] = s["gf"] - s["ga"]

            if gf > ga:
                s["won"] += 1
                s["points"] += 3
            elif gf == ga:
                s["drawn"] += 1
                s["points"] += 1
            else:
                s["lost"] += 1

    result = {}
    for group, teams in standings.items():
        sorted_teams = sorted(
            teams.items(),
            key=lambda x: (-x[1]["points"], -x[1]["gd"], -x[1]["gf"], x[0])
        )
        result[group] = [{"team": t, **s} for t, s in sorted_teams]

    return result


# ---------------------------------------------------------------------------
# Predictions  (CPU-heavy: Monte Carlo simulation of remaining group matches)
# ---------------------------------------------------------------------------

@app.get("/predictions")
async def get_predictions(simulate_delay: int = Query(0, ge=0, le=5000)):
    if simulate_delay > 0:
        time.sleep(simulate_delay / 1000.0)

    NUM_SIMS = 20000
    GOAL_WEIGHTS = [20, 30, 25, 15, 7, 3]
    GOAL_VALUES = [0, 1, 2, 3, 4, 5]

    conn = get_db()
    rows = conn.execute("""
        SELECT m.*, t1.name AS team1_name, t2.name AS team2_name, g.name AS group_name
        FROM matches m
        JOIN teams t1 ON m.team1_id = t1.id
        JOIN teams t2 ON m.team2_id = t2.id
        JOIN groups_table g ON m.group_id = g.id
        ORDER BY g.name
    """).fetchall()
    conn.close()

    if not rows:
        return {}

    groups_matches = {}
    for r in rows:
        r = dict(r)
        g = r["group_name"]
        groups_matches.setdefault(g, []).append(r)

    results = {}

    for group, matches in groups_matches.items():
        standings = {}
        for m in matches:
            for key in ["team1_name", "team2_name"]:
                t = m[key]
                if t not in standings:
                    standings[t] = {"played": 0, "points": 0, "gf": 0, "ga": 0, "gd": 0}

        for m in matches:
            if m["played"]:
                t1, t2 = m["team1_name"], m["team2_name"]
                s1, s2 = m["score_ft_team1"], m["score_ft_team2"]
                for t, gf_, ga_ in [(t1, s1, s2), (t2, s2, s1)]:
                    standings[t]["played"] += 1
                    standings[t]["gf"] += gf_
                    standings[t]["ga"] += ga_
                    standings[t]["gd"] = standings[t]["gf"] - standings[t]["ga"]
                    if gf_ > ga_:
                        standings[t]["points"] += 3
                    elif gf_ == ga_:
                        standings[t]["points"] += 1

        unfinished = [m for m in matches if not m["played"]]
        if not unfinished:
            ordered = sorted(standings.items(), key=lambda x: (-x[1]["points"], -x[1]["gd"], -x[1]["gf"]))
            results[group] = [
                {"team": t, "qualify_pct": 100.0 if i < 2 else 0.0, **s}
                for i, (t, s) in enumerate(ordered)
            ]
            continue

        sim_wins = {t: 0 for t in standings}
        for _ in range(NUM_SIMS):
            sim = {t: dict(s) for t, s in standings.items()}
            for m in unfinished:
                g1 = random.choices(GOAL_VALUES, weights=GOAL_WEIGHTS)[0]
                g2 = random.choices(GOAL_VALUES, weights=GOAL_WEIGHTS)[0]
                t1, t2 = m["team1_name"], m["team2_name"]
                for t, gf_, ga_ in [(t1, g1, g2), (t2, g2, g1)]:
                    sim[t]["gf"] += gf_
                    sim[t]["ga"] += ga_
                    sim[t]["gd"] = sim[t]["gf"] - sim[t]["ga"]
                    if gf_ > ga_:
                        sim[t]["points"] += 3
                    elif gf_ == ga_:
                        sim[t]["points"] += 1

            top2 = sorted(sim.items(), key=lambda x: (-x[1]["points"], -x[1]["gd"], -x[1]["gf"]))[:2]
            for t, _ in top2:
                sim_wins[t] += 1

        # CPU burn: ensure we actually do measurable CPU work
        _ = [i * i for i in range(5000)]

        ordered = sorted(standings.items(), key=lambda x: (-x[1]["points"], -x[1]["gd"], -x[1]["gf"]))
        results[group] = [
            {
                "team": t,
                "qualify_pct": round(sim_wins[t] / NUM_SIMS * 100, 1),
                "played": s["played"],
                "points": s["points"],
                "gd": s["gd"]
            }
            for t, s in ordered
        ]

    return results