# PitchPulse — World Cup 2026 Live Score Demo

A 3-microservice demo app for a DevOps portfolio. Shows live-ish scores, group standings, and Monte Carlo predictions for the FIFA World Cup 2026.

## Architecture

| Service | Role | Tech |
|---|---|---|
| **sync-service** | Background worker that fetches match data from the openfootball API every 5 minutes and writes it to a shared SQLite DB. Exposes no ports. | Python stdlib |
| **match-api** | REST API that reads from the shared DB. Endpoints: `GET /health`, `/teams`, `/groups`, `/matches`, `/matches/:id`, `/standings`, `/predictions`. Supports `?simulate_delay=ms` for latency testing and a CPU-heavy `/predictions` endpoint (Monte Carlo) for load-testing autoscaling. | FastAPI + uvicorn |
| **frontend** | Single-page HTML/JS app with a dark scoreboard-themed UI. Shows match list (auto-refresh every 15s), group standings, and qualification predictions. Calls match-api directly from the browser. | Vanilla HTML/CSS/JS |

## Quick Start

```bash
docker compose up --build
```

Then open **http://localhost:3000** in your browser.

The sync-service will fetch data on startup (give it ~10s), the match-api waits for the DB to exist, and the frontend auto-refreshes matches every 15 seconds.

## API Endpoints

| Endpoint | Description |
|---|---|
| `GET /health` | Returns 200 — for k8s probes |
| `GET /teams` | List all teams |
| `GET /groups` | List all groups |
| `GET /matches?group=X&team=Y&simulate_delay=ms` | List matches (filterable) |
| `GET /matches/:id` | Single match detail with goals |
| `GET /standings?simulate_delay=ms` | Group standings sorted by points |
| `GET /predictions?simulate_delay=ms` | CPU-heavy Monte Carlo (20k sims) |

## Load Testing Notes

- Add `?simulate_delay=500` to any endpoint to simulate 500ms latency
- `/predictions` runs 20,000 Monte Carlo simulations — useful for testing CPU-based autoscaling
- Request logging middleware logs every request with duration in ms

## Next Steps (Your DevOps Layer)

1. Write Dockerfiles for each service
2. Add `docker-compose` healthchecks
3. Deploy to Kubernetes with Deployments + Services + HPA
4. Add CI/CD (GitHub Actions)
5. Add observability (Prometheus metrics, structured logging)
