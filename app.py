import csv
import functools
import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import click
from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from lottery import GROUP_COUNT, PARTICIPANT_COUNT, secure_tickets

APP_NAME = "52pi年会活动组队抽签机"
LOGIN_ATTEMPTS = {}
LOGIN_LOCK = threading.Lock()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    Path(app.instance_path).mkdir(parents=True, exist_ok=True)
    app.config.from_mapping(
        DATABASE=os.environ.get("CHOSENONE_DATABASE", str(Path(app.instance_path) / "chosenone.sqlite3")),
        BASE_URL=os.environ.get("CHOSENONE_BASE_URL", ""),
        MAX_CONTENT_LENGTH=64 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("CHOSENONE_HTTPS") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 12,
    )
    if test_config:
        app.config.update(test_config)
    app.secret_key = load_or_create_secret(app.instance_path)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    with app.app_context():
        db = get_db()
        with Path(app.root_path, "schema.sql").open(encoding="utf-8") as schema:
            db.executescript(schema.read())

    @app.teardown_appcontext
    def close_db(exception=None):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def protect_post_requests():
        if request.method == "POST":
            expected = session.get("csrf_token", "")
            supplied = request.form.get("csrf_token", "")
            if not expected or not hmac.compare_digest(expected, supplied):
                abort(403)

    @app.after_request
    def secure_response(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def template_helpers():
        return {"app_name": APP_NAME, "csrf_token": csrf_token}

    @app.template_filter("display_time")
    def display_time(value):
        if not value:
            return ""
        return datetime.fromisoformat(value).astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S")

    @app.route("/")
    def index():
        return redirect(url_for("draw"))

    @app.route("/draw", methods=["GET", "POST"])
    def draw():
        db = get_db()
        event = latest_event(db)
        if event is None:
            return render_template("draw.html", event=None, participants=[], participant=None)
        error = None
        just_drawn = False
        status_code = 200

        if request.method == "POST":
            try:
                participant_id = int(request.form.get("participant_id", ""))
            except ValueError:
                participant_id = 0
            try:
                db.execute("BEGIN IMMEDIATE")
                event = latest_event(db)
                participant = db.execute(
                    "SELECT * FROM participants WHERE id = ? AND event_id = ?",
                    (participant_id, event["id"]),
                ).fetchone()
                if participant is None:
                    error = "请选择本次活动名单中的本人姓名。"
                    status_code = 400
                    db.rollback()
                elif participant["drawn_at"]:
                    session["drawn_event_id"] = event["id"]
                    session["drawn_participant_id"] = participant["id"]
                    db.commit()
                elif event["status"] != "open":
                    error = "活动当前已暂停，请联系主持人恢复抽签。"
                    status_code = 423
                    db.rollback()
                else:
                    ticket_index = event["next_ticket"]
                    group_number = event["tickets"][ticket_index]
                    drawn_at = utc_now()
                    draw_order = ticket_index + 1
                    changed = db.execute(
                        "UPDATE participants SET group_number = ?, drawn_at = ?, draw_order = ? "
                        "WHERE id = ? AND drawn_at IS NULL",
                        (group_number, drawn_at, draw_order, participant_id),
                    ).rowcount
                    if changed:
                        completed = draw_order == PARTICIPANT_COUNT
                        db.execute(
                            "UPDATE events SET next_ticket = ?, status = ?, completed_at = ? WHERE id = ?",
                            (
                                draw_order,
                                "completed" if completed else "open",
                                drawn_at if completed else None,
                                event["id"],
                            ),
                        )
                        details = canonical_json({"draw_order": draw_order, "participant_id": participant_id, "group_number": group_number})
                        db.execute(
                            "INSERT INTO audit_logs(event_id, action, details, created_at) VALUES (?, 'draw', ?, ?)",
                            (event["id"], details, drawn_at),
                        )
                        just_drawn = True
                    session["drawn_event_id"] = event["id"]
                    session["drawn_participant_id"] = participant_id
                    db.commit()
            except Exception:
                if db.in_transaction:
                    db.rollback()
                raise

        event = latest_event(db)
        participants = db.execute(
            "SELECT * FROM participants WHERE event_id = ? ORDER BY position", (event["id"],)
        ).fetchall()
        participant = None
        if session.get("drawn_event_id") == event["id"]:
            participant = db.execute(
                "SELECT * FROM participants WHERE id = ? AND event_id = ? AND drawn_at IS NOT NULL",
                (session.get("drawn_participant_id"), event["id"]),
            ).fetchone()
        return render_template(
            "draw.html", event=event, participants=participants, participant=participant,
            error=error, just_drawn=just_drawn,
        ), status_code

    @app.post("/draw/clear")
    def clear_draw():
        session.pop("drawn_event_id", None)
        session.pop("drawn_participant_id", None)
        return redirect(url_for("draw"))

    @app.get("/d/<token>")
    def old_personal_link(token):
        return redirect(url_for("draw"))

    @app.get("/board")
    def board():
        return render_template("board.html")

    @app.get("/api/board")
    def board_api():
        db = get_db()
        event = latest_event(db)
        if event is None:
            return jsonify({"status": "empty", "total": PARTICIPANT_COUNT, "drawn_count": 0})
        total = db.execute("SELECT COUNT(*) FROM participants WHERE event_id = ?", (event["id"],)).fetchone()[0]
        participants = db.execute(
            "SELECT name, group_number, drawn_at FROM participants "
            "WHERE event_id = ? AND drawn_at IS NOT NULL ORDER BY draw_order", (event["id"],)
        ).fetchall()
        groups = []
        for group_number, group_name in enumerate(event["group_names"], start=1):
            members = [
                {"name": p["name"], "drawn_at": p["drawn_at"]}
                for p in participants if p["group_number"] == group_number
            ]
            groups.append({
                "number": group_number, "name": group_name,
                "size": event["group_sizes"][group_number - 1], "members": members,
            })
        return jsonify({
            "status": event["status"], "total": total, "drawn_count": len(participants),
            "groups": groups, "commitment": event["commitment"],
            "audit_url": url_for("public_audit", event_id=event["id"]) if event["status"] == "completed" else None,
        })

    @app.get("/audit/<int:event_id>")
    def public_audit(event_id):
        db = get_db()
        event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if event is None:
            abort(404)
        if event["status"] != "completed":
            abort(403)
        document = audit_document(db, event_view(event))
        return Response(
            canonical_json(document), mimetype="application/json; charset=utf-8",
            headers={"X-Audit-SHA256": event["commitment"]},
        )

    @app.route("/admin/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            address = request.remote_addr or "unknown"
            if login_blocked(address):
                error = "尝试次数过多，请 5 分钟后再试。"
            else:
                row = get_db().execute("SELECT value FROM settings WHERE key = 'admin_password_hash'").fetchone()
                if row and check_password_hash(row[0], request.form.get("password", "")):
                    with LOGIN_LOCK:
                        LOGIN_ATTEMPTS.pop(address, None)
                    session.clear()
                    session["admin"] = True
                    session["csrf_token"] = secrets.token_urlsafe(32)
                    session.permanent = True
                    return redirect(url_for("admin"))
                record_login_failure(address)
                error = "密码不正确。"
        return render_template("login.html", error=error)

    @app.post("/admin/logout")
    @admin_required
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/admin")
    @admin_required
    def admin():
        db = get_db()
        event = latest_event(db)
        participants = []
        if event:
            participants = db.execute(
                "SELECT * FROM participants WHERE event_id = ? ORDER BY position", (event["id"],)
            ).fetchall()
        return render_template(
            "admin.html", event=event, participants=participants,
            shared_link=f"{event['base_url']}{url_for('draw')}" if event else None,
            drawn_count=sum(1 for p in participants if p["drawn_at"]),
            default_names="\n".join(f"同事{n:02d}" for n in range(1, PARTICIPANT_COUNT + 1)),
            default_base_url=app.config["BASE_URL"] or request.host_url.rstrip("/"),
        )

    @app.post("/admin/event")
    @admin_required
    def create_event():
        db = get_db()
        if latest_event(db) is not None:
            flash("已有活动。请先导出结果，再在页面底部重置活动。", "error")
            return redirect(url_for("admin"))
        names = [name.strip() for name in request.form.get("names", "").splitlines() if name.strip()]
        group_names = [request.form.get(f"group_name_{n}", "").strip() for n in range(1, 6)]
        base_url = request.form.get("base_url", "").strip().rstrip("/")
        if len(names) != PARTICIPANT_COUNT:
            flash("名单必须恰好包含 25 人，每行一个姓名。", "error")
            return redirect(url_for("admin"))
        if any(not name or len(name) > 30 for name in names):
            flash("姓名不能为空，且每个姓名不能超过 30 个字符。", "error")
            return redirect(url_for("admin"))
        if any(not name or len(name) > 20 for name in group_names):
            flash("请填写 5 个组名，每个组名不超过 20 个字符。", "error")
            return redirect(url_for("admin"))
        if not valid_base_url(base_url):
            flash("分发地址必须是完整的 http:// 或 https:// 地址，且不能带路径。", "error")
            return redirect(url_for("admin"))

        group_sizes, tickets = secure_tickets()
        created_at = utc_now()
        manifest = {
            "format": "52pi-chosenone-shared-draw-v1", "event": APP_NAME,
            "created_at": created_at, "random_salt": secrets.token_urlsafe(32),
            "group_names": group_names, "group_sizes": group_sizes, "shuffled_tickets": tickets,
        }
        manifest_json = canonical_json(manifest)
        commitment = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
        try:
            db.execute("BEGIN IMMEDIATE")
            if latest_event(db) is not None:
                db.rollback()
                flash("另一项活动刚刚创建，请刷新页面。", "error")
                return redirect(url_for("admin"))
            cursor = db.execute(
                "INSERT INTO events(name, base_url, status, group_names_json, group_sizes_json, "
                "tickets_json, next_ticket, commitment, manifest_json, created_at) "
                "VALUES (?, ?, 'open', ?, ?, ?, 0, ?, ?, ?)",
                (APP_NAME, base_url, canonical_json(group_names), canonical_json(group_sizes),
                 canonical_json(tickets), commitment, manifest_json, created_at),
            )
            event_id = cursor.lastrowid
            db.executemany(
                "INSERT INTO participants(event_id, position, name) VALUES (?, ?, ?)",
                [(event_id, position, name) for position, name in enumerate(names, start=1)],
            )
            db.execute(
                "INSERT INTO audit_logs(event_id, action, details, created_at) VALUES (?, 'create', ?, ?)",
                (event_id, commitment, created_at),
            )
            db.commit()
        except Exception:
            if db.in_transaction:
                db.rollback()
            raise
        flash("活动已创建。25 个签位已安全洗乱，姓名只会在本人点击抽签时与组别绑定。", "success")
        return redirect(url_for("admin"))

    @app.post("/admin/toggle")
    @admin_required
    def toggle_event():
        db = get_db()
        event = latest_event(db)
        if event is None or event["status"] == "completed":
            flash("当前没有可以暂停或恢复的活动。", "error")
            return redirect(url_for("admin"))
        new_status = "paused" if event["status"] == "open" else "open"
        db.execute("UPDATE events SET status = ? WHERE id = ?", (new_status, event["id"]))
        db.execute(
            "INSERT INTO audit_logs(event_id, action, details, created_at) VALUES (?, ?, '', ?)",
            (event["id"], new_status, utc_now()),
        )
        flash("抽签已暂停。" if new_status == "paused" else "抽签已恢复。", "success")
        return redirect(url_for("admin"))

    @app.get("/admin/event/<int:event_id>/links.csv")
    @admin_required
    def export_links(event_id):
        event = get_db().execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if event is None:
            abort(404)
        output, writer = csv_output(["公共抽签链接（所有同事共用）"])
        writer.writerow([event["base_url"] + url_for("draw")])
        return csv_response(output, "52pi-shared-draw-link.csv")

    @app.get("/admin/event/<int:event_id>/results.csv")
    @admin_required
    def export_results(event_id):
        db = get_db()
        event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if event is None:
            abort(404)
        event = event_view(event)
        participants = db.execute(
            "SELECT * FROM participants WHERE event_id = ? ORDER BY position", (event_id,)
        ).fetchall()
        output, writer = csv_output(["名单序号", "抽签顺序", "姓名", "组别", "抽签时间（北京时间）"])
        for p in participants:
            writer.writerow([
                p["position"], p["draw_order"] or "", csv_safe(p["name"]),
                event["group_names"][p["group_number"] - 1] if p["group_number"] else "",
                display_time(p["drawn_at"]),
            ])
        return csv_response(output, "52pi-draw-results.csv")

    @app.get("/admin/event/<int:event_id>/audit.json")
    @admin_required
    def export_audit(event_id):
        db = get_db()
        event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if event is None:
            abort(404)
        if event["status"] != "completed":
            flash("全部抽签完成后才能公开审计材料。", "error")
            return redirect(url_for("admin"))
        document = audit_document(db, event_view(event))
        return Response(
            canonical_json(document).encode("utf-8"), mimetype="application/json; charset=utf-8",
            headers={
                "Content-Disposition": f"attachment; filename=52pi-audit-{event_id}.json",
                "X-Audit-SHA256": event["commitment"],
            },
        )

    @app.post("/admin/reset")
    @admin_required
    def reset_events():
        if request.form.get("confirmation") != "RESET":
            flash("请输入大写 RESET 以确认重置。", "error")
            return redirect(url_for("admin"))
        db = get_db()
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM events")
        db.commit()
        session.pop("drawn_event_id", None)
        session.pop("drawn_participant_id", None)
        session["csrf_token"] = secrets.token_urlsafe(32)
        flash("活动数据已清除，管理员密码保持不变。现在可以创建新活动。", "success")
        return redirect(url_for("admin"))

    @app.errorhandler(403)
    @app.errorhandler(404)
    def show_error(error):
        message = "链接无效或页面不存在。" if error.code == 404 else "当前操作不可用。"
        return render_template("message.html", message=message), error.code

    @app.cli.command("init-admin")
    def init_admin_command():
        """Set the administrator password from CHOSENONE_ADMIN_PASSWORD."""
        password = os.environ.get("CHOSENONE_ADMIN_PASSWORD", "")
        if len(password) < 12:
            raise click.ClickException("CHOSENONE_ADMIN_PASSWORD 至少需要 12 个字符。")
        get_db().execute(
            "INSERT INTO settings(key, value) VALUES ('admin_password_hash', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (generate_password_hash(password),),
        )
        click.echo("管理员密码已设置。")

    return app


def load_or_create_secret(instance_path):
    secret_path = Path(instance_path) / "secret_key"
    try:
        descriptor = os.open(secret_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return secret_path.read_text(encoding="ascii").strip()
    with os.fdopen(descriptor, "w", encoding="ascii") as secret_file:
        secret = secrets.token_hex(32)
        secret_file.write(secret)
    return secret


def get_db():
    if "db" not in g:
        from flask import current_app
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10, isolation_level=None)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
        g.db.execute("PRAGMA journal_mode = WAL")
        g.db.execute("PRAGMA busy_timeout = 10000")
    return g.db


def latest_event(db):
    row = db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 1").fetchone()
    return event_view(row) if row else None


def event_view(row):
    event = dict(row)
    event["group_names"] = json.loads(event.pop("group_names_json"))
    event["group_sizes"] = json.loads(event.pop("group_sizes_json"))
    event["tickets"] = json.loads(event["tickets_json"])
    return event


def audit_document(db, event):
    draws = db.execute(
        "SELECT draw_order, name, group_number, drawn_at FROM participants "
        "WHERE event_id = ? AND drawn_at IS NOT NULL ORDER BY draw_order", (event["id"],)
    ).fetchall()
    return {
        "verification": "SHA-256 of canonical_json(initial_manifest)",
        "commitment": event["commitment"],
        "initial_manifest": json.loads(event["manifest_json"]),
        "draws": [
            {
                "draw_order": p["draw_order"], "name": p["name"],
                "group_number": p["group_number"],
                "group_name": event["group_names"][p["group_number"] - 1],
                "drawn_at": p["drawn_at"],
            } for p in draws
        ],
    }


def csrf_token():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]


def admin_required(view):
    @functools.wraps(view)
    def wrapped_view(**kwargs):
        if not session.get("admin"):
            return redirect(url_for("login"))
        return view(**kwargs)
    return wrapped_view


def valid_base_url(value):
    try:
        parsed = urlsplit(value)
        parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme in {"http", "https"} and bool(parsed.hostname)
        and not parsed.username and not parsed.password and parsed.path in {"", "/"}
        and not parsed.query and not parsed.fragment
    )


def csv_output(header):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(header)
    return output, writer


def csv_safe(value):
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def csv_response(output, filename):
    return Response(
        ("\ufeff" + output.getvalue()).encode("utf-8"),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def login_blocked(address):
    now = time.monotonic()
    with LOGIN_LOCK:
        failures, last_failure = LOGIN_ATTEMPTS.get(address, (0, 0))
        if now - last_failure >= 300:
            LOGIN_ATTEMPTS.pop(address, None)
            return False
        return failures >= 5


def record_login_failure(address):
    now = time.monotonic()
    with LOGIN_LOCK:
        failures, last_failure = LOGIN_ATTEMPTS.get(address, (0, 0))
        if now - last_failure >= 300:
            failures = 0
        LOGIN_ATTEMPTS[address] = (failures + 1, now)


app = create_app()
