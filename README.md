# MS9 — Goal Milestones & Badge Microservice

A **fully generic** achievement and badge service. Send it any numeric stats for any user and it awards badges when thresholds are met — transactionally, so badges are never partially awarded or lost.

## What it does
- Evaluates any numeric stat dict against configurable badge criteria
- Supports `lte`, `gte`, `eq`, `lt`, `gt` operators
- Awards badges transactionally (ACID — all-or-nothing)
- Returns full badge gallery per user (locked + unlocked)
- Add new badges via API with zero code changes

## Quick start
```bash
pip install -r requirements.txt
python app.py          # runs on port 5009
```

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check |
| POST | `/milestones/check` | Check + award badges for a user |
| GET | `/badges?user_id=abc` | Full gallery (locked + unlocked) |
| GET | `/badges/definitions` | All badge definitions |
| POST | `/badges/definitions` | Add a new badge |
| DELETE | `/badges/definitions/<id>` | Remove a badge |
| GET | `/users/<user_id>/badges` | Earned badges only |

### Check milestones
```json
POST /milestones/check
{
  "user_id": "user_123",
  "stats": {
    "calories": 1750,
    "protein_g": 115.0,
    "fiber_g": 28.5
  }
}
```
```json
{
  "user_id": "user_123",
  "newly_unlocked": [
    { "id": 1, "name": "Calorie Crusher", "icon": "🔥", "description": "Stay under 2000 calories" }
  ],
  "count": 1
}
```

### Add a custom badge
```json
POST /badges/definitions
{
  "name": "Step Master",
  "description": "Walk 10,000 steps in a day",
  "icon": "👟",
  "criteria_field": "steps",
  "criteria_op": "gte",
  "criteria_value": 10000
}
```
Criteria operators: `gte` (≥), `lte` (≤), `gt` (>), `lt` (<), `eq` (=)

## Using it in your project

The service is **domain-agnostic** — it evaluates any `stats` dict you send it:

| Project | Example stats |
|---------|---------------|
| Calorie tracker | `{"calories": 1800, "protein_g": 95}` |
| Fitness app | `{"steps": 12000, "active_minutes": 45}` |
| Learning app | `{"lessons_completed": 5, "streak_days": 7}` |
| Finance app | `{"savings_amount": 500, "transactions": 12}` |

New badge criteria are just DB rows — no code changes needed to extend the system.

## Why transactions matter
The `POST /milestones/check` endpoint wraps all badge inserts in a single SQLite transaction. If the app crashes mid-award, either all new badges for that check are committed, or none are. A user will never lose an earned badge due to a partial write.

## Environment variables
| Variable | Default | Description |
|----------|---------|-------------|
| `PORT` | `5009` | Port to run on |
| `DB_PATH` | `data.db` | SQLite database path |
| `DEBUG` | `false` | Enable Flask debug mode |
