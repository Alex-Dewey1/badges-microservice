"""
MS9 - Goal Milestones & Badge Microservice
===========================================
A generic, reusable achievement and badge service.
Evaluates any numeric stats against configurable badge criteria.

Completely decoupled — receives stats from ANY caller via HTTP POST.
Does not know or care about calories, workouts, or any specific domain.
"""

import os
import json
import sqlite3
from datetime import datetime
from flask import Flask, request, jsonify

app = Flask(__name__)
DB_PATH = os.environ.get("DB_PATH", "data.db")


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")  # safe for concurrent writes
    return conn


def init_db():
    with get_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS badges (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                name            TEXT NOT NULL UNIQUE,
                description     TEXT,
                icon            TEXT,          -- emoji or icon name
                criteria_field  TEXT NOT NULL, -- the stats key to check, e.g. "calories"
                criteria_op     TEXT NOT NULL, -- "lte", "gte", "eq"
                criteria_value  REAL NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS user_badges (
                user_id    TEXT NOT NULL,
                badge_id   INTEGER NOT NULL,
                earned_at  TEXT NOT NULL,
                PRIMARY KEY (user_id, badge_id),
                FOREIGN KEY (badge_id) REFERENCES badges(id)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_user_badges ON user_badges(user_id)")
        db.commit()
        _seed_defaults(db)


def _seed_defaults(db):
    """Seed example badges if the table is empty. Customise or delete these."""
    count = db.execute("SELECT COUNT(*) FROM badges").fetchone()[0]
    if count > 0:
        return

    badges = [
        ("Calorie Crusher",  "Stay under 2000 calories in a day",  "🔥", "calories",  "lte", 2000),
        ("Light Eater",      "Stay under 1500 calories in a day",  "🥗", "calories",  "lte", 1500),
        ("Protein Power",    "Hit 100g of protein in a day",       "💪", "protein_g", "gte", 100),
        ("Macro Master",     "Hit 150g of protein in a day",       "🏆", "protein_g", "gte", 150),
        ("Fiber Champion",   "Consume 30g of fiber in a day",      "🌾", "fiber_g",   "gte", 30),
    ]
    db.executemany(
        "INSERT OR IGNORE INTO badges (name, description, icon, criteria_field, criteria_op, criteria_value) VALUES (?,?,?,?,?,?)",
        badges
    )
    db.commit()


# ---------------------------------------------------------------------------
# Criteria evaluation
# ---------------------------------------------------------------------------

OPERATORS = {
    "lte": lambda a, b: a <= b,
    "gte": lambda a, b: a >= b,
    "eq":  lambda a, b: abs(a - b) < 0.001,
    "lt":  lambda a, b: a < b,
    "gt":  lambda a, b: a > b,
}

def evaluate(badge, stats: dict) -> bool:
    """Check if a badge's criteria is met by the provided stats dict."""
    field = badge["criteria_field"]
    op    = badge["criteria_op"]
    val   = badge["criteria_value"]

    if field not in stats:
        return False

    op_fn = OPERATORS.get(op)
    if not op_fn:
        return False

    try:
        return op_fn(float(stats[field]), float(val))
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "ms9-badges"})


@app.route("/milestones/check", methods=["POST"])
def check_milestones():
    """
    POST /milestones/check
    Called by any service with a user_id and stats dict.
    Checks all badges, awards newly earned ones transactionally.

    Body (JSON):
      user_id  – required, string
      stats    – required, object of numeric values
                 e.g. {"calories": 1840, "protein_g": 95, "fiber_g": 28}
    """
    body = request.get_json(force=True)

    if not body.get("user_id"):
        return jsonify({"error": "user_id is required"}), 400
    if not isinstance(body.get("stats"), dict):
        return jsonify({"error": "stats must be an object"}), 400

    user_id = body["user_id"]
    stats   = body["stats"]
    newly_unlocked = []

    # Transactional: either all new badges commit, or none do
    with get_db() as db:
        badges = db.execute("SELECT * FROM badges").fetchall()

        for badge in badges:
            already_earned = db.execute(
                "SELECT 1 FROM user_badges WHERE user_id=? AND badge_id=?",
                (user_id, badge["id"])
            ).fetchone()

            if already_earned:
                continue

            if evaluate(badge, stats):
                db.execute(
                    "INSERT INTO user_badges (user_id, badge_id, earned_at) VALUES (?,?,?)",
                    (user_id, badge["id"], datetime.utcnow().isoformat())
                )
                newly_unlocked.append({
                    "id":          badge["id"],
                    "name":        badge["name"],
                    "description": badge["description"],
                    "icon":        badge["icon"]
                })

        db.commit()  # atomic: all-or-nothing

    return jsonify({
        "user_id":        user_id,
        "newly_unlocked": newly_unlocked,
        "count":          len(newly_unlocked)
    })


@app.route("/badges")
def get_badge_gallery():
    """
    GET /badges?user_id=abc
    Returns ALL badges with locked/unlocked status for a user.
    """
    user_id = request.args.get("user_id")
    if not user_id:
        return jsonify({"error": "user_id is required"}), 400

    with get_db() as db:
        badges  = db.execute("SELECT * FROM badges ORDER BY id").fetchall()
        earned  = {
            row["badge_id"]: row["earned_at"]
            for row in db.execute(
                "SELECT badge_id, earned_at FROM user_badges WHERE user_id=?", (user_id,)
            ).fetchall()
        }

    gallery = []
    for badge in badges:
        unlocked = badge["id"] in earned
        gallery.append({
            "id":           badge["id"],
            "name":         badge["name"],
            "description":  badge["description"],
            "icon":         badge["icon"],
            "unlocked":     unlocked,
            "earned_at":    earned.get(badge["id"])
        })

    return jsonify({
        "user_id":        user_id,
        "total_badges":   len(gallery),
        "earned_count":   len(earned),
        "badges":         gallery
    })


@app.route("/badges/definitions")
def list_badge_definitions():
    """GET /badges/definitions — list all badge definitions (no user context)."""
    with get_db() as db:
        rows = db.execute("SELECT * FROM badges ORDER BY id").fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/badges/definitions", methods=["POST"])
def add_badge():
    """
    POST /badges/definitions — add a new badge definition.
    Body (JSON):
      name, description, icon, criteria_field, criteria_op, criteria_value
      criteria_op: "lte" | "gte" | "eq" | "lt" | "gt"
    """
    body = request.get_json(force=True)
    required = ["name", "criteria_field", "criteria_op", "criteria_value"]
    if not all(k in body for k in required):
        return jsonify({"error": f"Required fields: {required}"}), 400
    if body["criteria_op"] not in OPERATORS:
        return jsonify({"error": f"criteria_op must be one of: {list(OPERATORS.keys())}"}), 400

    with get_db() as db:
        try:
            cur = db.execute(
                "INSERT INTO badges (name, description, icon, criteria_field, criteria_op, criteria_value) VALUES (?,?,?,?,?,?)",
                (body["name"], body.get("description"), body.get("icon"),
                 body["criteria_field"], body["criteria_op"], body["criteria_value"])
            )
            db.commit()
        except sqlite3.IntegrityError:
            return jsonify({"error": f"Badge '{body['name']}' already exists"}), 409

    return jsonify({"id": cur.lastrowid, "status": "created"}), 201


@app.route("/badges/definitions/<int:badge_id>", methods=["DELETE"])
def delete_badge(badge_id):
    """DELETE /badges/definitions/<id> — remove a badge definition."""
    with get_db() as db:
        db.execute("DELETE FROM badges WHERE id=?", (badge_id,))
        db.execute("DELETE FROM user_badges WHERE badge_id=?", (badge_id,))
        db.commit()
    return jsonify({"status": "deleted", "id": badge_id})


@app.route("/users/<user_id>/badges")
def user_badges(user_id):
    """GET /users/<user_id>/badges — just the earned badges for a user."""
    with get_db() as db:
        rows = db.execute(
            """SELECT b.*, ub.earned_at FROM badges b
               JOIN user_badges ub ON b.id = ub.badge_id
               WHERE ub.user_id = ? ORDER BY ub.earned_at DESC""",
            (user_id,)
        ).fetchall()
    return jsonify([dict(r) for r in rows])


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5009))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("DEBUG", "false") == "true")
