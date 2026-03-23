import sqlite3
import uuid
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from config import Config


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)

    if test_config:
        app.config.update(test_config)

    database_path = app.config["DATABASE"]
    Path(database_path).parent.mkdir(parents=True, exist_ok=True)

    def get_db():
        if "db" not in g:
            g.db = sqlite3.connect(app.config["DATABASE"])
            g.db.row_factory = sqlite3.Row
            g.db.execute("PRAGMA foreign_keys = ON")
        return g.db

    def close_db(_error=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    def init_db():
        db = get_db()
        schema_path = Path(app.root_path) / "schema.sql"
        db.executescript(schema_path.read_text())
        db.commit()

    def get_session_voter_id():
        voter_id = session.get("session_voter_id")
        if not voter_id:
            voter_id = uuid.uuid4().hex
            session["session_voter_id"] = voter_id
        return voter_id

    def get_poll_or_404(poll_id):
        db = get_db()
        poll = db.execute(
            "SELECT id, question, created_at FROM polls WHERE id = ?",
            (poll_id,),
        ).fetchone()
        if poll is None:
            abort(404)
        return poll

    def get_poll_options(poll_id):
        db = get_db()
        return db.execute(
            """
            SELECT id, poll_id, option_number, option_text
            FROM poll_options
            WHERE poll_id = ?
            ORDER BY option_number ASC
            """,
            (poll_id,),
        ).fetchall()

    def get_results(poll_id):
        db = get_db()
        rows = db.execute(
            """
            SELECT
                o.id,
                o.option_number,
                o.option_text,
                COUNT(v.id) AS votes
            FROM poll_options AS o
            LEFT JOIN votes AS v
                ON v.option_id = o.id
            WHERE o.poll_id = ?
            GROUP BY o.id, o.option_number, o.option_text
            ORDER BY o.option_number ASC
            """,
            (poll_id,),
        ).fetchall()

        total_votes = sum(row["votes"] for row in rows)
        results = []

        for row in rows:
            votes = row["votes"]
            percentage = (votes / total_votes * 100) if total_votes else 0
            results.append(
                {
                    "id": row["id"],
                    "option_number": row["option_number"],
                    "option_text": row["option_text"],
                    "votes": votes,
                    "percentage": round(percentage, 1),
                }
            )

        return {"total_votes": total_votes, "options": results}

    def has_voted(poll_id, session_voter_id):
        db = get_db()
        vote = db.execute(
            """
            SELECT id
            FROM votes
            WHERE poll_id = ? AND session_voter_id = ?
            """,
            (poll_id, session_voter_id),
        ).fetchone()
        return vote is not None

    @app.teardown_appcontext
    def teardown_db(error=None):
        close_db(error)

    @app.after_request
    def add_no_cache_headers(response):
        if app.debug:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    @app.route("/health")
    def health():
        return jsonify({"status": "ok"})

    @app.route("/")
    def index():
        db = get_db()
        polls = db.execute(
            """
            SELECT id, question, created_at
            FROM polls
            ORDER BY id DESC
            """
        ).fetchall()
        return render_template("index.html", polls=polls)

    @app.post("/polls")
    def create_poll():
        question = request.form.get("question", "").strip()
        raw_options = request.form.getlist("options")
        options = [option.strip() for option in raw_options if option.strip()]

        if not question:
            flash("A poll question is required.")
            return redirect(url_for("index"))

        if len(options) < 2:
            flash("At least two options are required.")
            return redirect(url_for("index"))

        if len(set(option.lower() for option in options)) != len(options):
            flash("Options must be unique.")
            return redirect(url_for("index"))

        db = get_db()
        cursor = db.execute(
            "INSERT INTO polls (question) VALUES (?)",
            (question,),
        )
        poll_id = cursor.lastrowid

        db.executemany(
            """
            INSERT INTO poll_options (poll_id, option_number, option_text)
            VALUES (?, ?, ?)
            """,
            [
                (poll_id, index, option_text)
                for index, option_text in enumerate(options, start=1)
            ],
        )
        db.commit()

        return redirect(url_for("poll_detail", poll_id=poll_id))

    @app.route("/polls/<int:poll_id>")
    def poll_detail(poll_id):
        poll = get_poll_or_404(poll_id)
        session_voter_id = get_session_voter_id()
        voted = has_voted(poll_id, session_voter_id)
        results = get_results(poll_id) if voted else None
        options = get_poll_options(poll_id)

        return render_template(
            "poll.html",
            poll=poll,
            options=options,
            has_voted=voted,
            results=results,
        )

    @app.post("/polls/<int:poll_id>/vote")
    def vote(poll_id):
        poll = get_poll_or_404(poll_id)
        del poll

        option_id = request.form.get("option_id", type=int)
        session_voter_id = get_session_voter_id()
        db = get_db()

        if has_voted(poll_id, session_voter_id):
            flash("This browser session has already voted on this poll.")
            return redirect(url_for("poll_detail", poll_id=poll_id))

        option = db.execute(
            """
            SELECT id
            FROM poll_options
            WHERE id = ? AND poll_id = ?
            """,
            (option_id, poll_id),
        ).fetchone()

        if option is None:
            abort(400)

        db.execute(
            """
            INSERT INTO votes (poll_id, option_id, session_voter_id)
            VALUES (?, ?, ?)
            """,
            (poll_id, option_id, session_voter_id),
        )
        db.commit()

        return redirect(url_for("poll_detail", poll_id=poll_id))

    @app.get("/polls/<int:poll_id>/results")
    def poll_results(poll_id):
        get_poll_or_404(poll_id)
        session_voter_id = get_session_voter_id()

        if not has_voted(poll_id, session_voter_id):
            return jsonify({"results_available": False, "message": "Vote required"}), 200

        return jsonify(get_results(poll_id))

    with app.app_context():
        init_db()

    app.get_db = get_db
    app.init_db = init_db
    return app


app = create_app()
