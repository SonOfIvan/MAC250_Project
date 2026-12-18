"""
Simple front end for the `youtube` MySQL database (Flask), written with classes.

Pages:
  /                 All channels with subscriber / video / post counts
  /channel/<id>     A channel's videos, posts and subscribers (+ forms to add)
  /video/<id>       A video and its comments (+ comment form); each visit adds a view
  /post/<id>        A post and its comments (+ comment form)
  /users            All users (+ form to add a user)

How the code is organised:
  Database            opens connections, runs SQL, turns MySQL errors into friendly text
  Model classes       User, Channel, Video, Post, Comment, Subscription (one row each)
  Repository classes  one per table; all the SQL lives here
  YouTubeApp          the Flask app; each page is a method and holds no SQL

Setup (once, in a terminal opened in this folder):
    py -m pip install flask mysql-connector-python

Run:
    py youtube_app.py
Then open http://127.0.0.1:5000
"""

import re
from dataclasses import dataclass, fields
from datetime import datetime
from typing import Optional

from flask import Flask, request, redirect, url_for, render_template, flash, abort
from jinja2 import DictLoader
import mysql.connector
from mysql.connector import Error, errorcode


# ===========================================================================
# Database
# ===========================================================================
class Database:
    """Wraps the MySQL connection settings and the two ways of running SQL."""

    def __init__(self, **config):
        self.config = config

    def _connect(self):
        return mysql.connector.connect(**self.config)

    def query(self, sql, params=(), one=False):
        """Run a SELECT and return rows as dictionaries (or one row / None)."""
        conn = self._connect()
        try:
            cur = conn.cursor(dictionary=True)
            cur.execute(sql, params)
            rows = cur.fetchall()
            return (rows[0] if rows else None) if one else rows
        finally:
            conn.close()

    def execute(self, sql, params=()):
        """Run an INSERT / UPDATE / DELETE and commit it."""
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def friendly_error(e):
        if e.errno == errorcode.ER_DUP_ENTRY:
            return "Someone else saved at the same moment. Please try again."
        if e.errno == errorcode.ER_NO_REFERENCED_ROW_2:
            return "The selected user, channel, video or post doesn't exist."
        if e.errno == errorcode.ER_BAD_NULL_ERROR:
            return "A required field was left empty."
        if e.errno == errorcode.ER_ACCESS_DENIED_ERROR:
            return "MySQL rejected the username or password. Check DB_CONFIG in youtube_app.py."
        if e.errno == errorcode.ER_BAD_DB_ERROR:
            return "The youtube database doesn't exist. Run your schema script in Workbench first."
        if e.errno == 2003:
            return "Can't reach MySQL. Make sure the MySQL84 service is running (services.msc)."
        return f"Database error: {e}"


# ===========================================================================
# Models: one object per row
# ===========================================================================
class Model:
    """Base class: builds a model from a database row, ignoring extra columns."""

    @classmethod
    def from_row(cls, row):
        if row is None:
            return None
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in row.items() if k in names})


@dataclass
class User(Model):
    ROLES = ("member", "moderator", "admin")

    user_id: int
    username: Optional[str] = None
    role: Optional[str] = None
    created_at: Optional[datetime] = None
    # counts, filled in by UserRepository.all_with_stats()
    channels: int = 0
    subscriptions: int = 0
    comments: int = 0


@dataclass
class Channel(Model):
    channel_id: int
    user_id: Optional[int] = None
    channel_name: Optional[str] = None
    description: Optional[str] = None
    owner: Optional[str] = None          # owner's username
    subscribers: int = 0
    video_count: int = 0
    post_count: int = 0


@dataclass
class Video(Model):
    kind = "video"

    video_id: int
    title: Optional[str] = None
    URL: Optional[str] = None
    channel_id: Optional[int] = None
    view_count: int = 0
    duration: int = 0                    # length in seconds
    created_at: Optional[datetime] = None
    channel_name: Optional[str] = None
    comments: int = 0

    @property
    def id(self):
        return self.video_id

    @property
    def duration_text(self):
        return self.format_seconds(self.duration)

    @staticmethod
    def format_seconds(total):
        """245 -> '4:05', 3723 -> '1:02:03'."""
        hours, rest = divmod(round(total or 0), 3600)
        minutes, seconds = divmod(rest, 60)
        return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"

    @staticmethod
    def parse_duration(text):
        """Accept '245', '4:05' or '1:02:03' and return seconds. Raises ValueError."""
        parts = text.strip().split(":")
        if not 1 <= len(parts) <= 3 or not all(p.isdigit() for p in parts):
            raise ValueError("Duration must look like 245, 4:05 or 1:02:03.")
        seconds = 0
        for p in parts:
            seconds = seconds * 60 + int(p)
        if seconds <= 0:
            raise ValueError("Duration must be more than 0 seconds.")
        return seconds


@dataclass
class Post(Model):
    kind = "post"
    STATUSES = ("published", "draft", "archived")

    post_id: int
    title: Optional[str] = None
    body: Optional[str] = None
    channel_id: Optional[int] = None
    status: Optional[str] = None
    created_at: Optional[datetime] = None
    channel_name: Optional[str] = None
    comments: int = 0

    @property
    def id(self):
        return self.post_id


@dataclass
class Comment(Model):
    comment_id: int
    title: Optional[str] = None
    body: Optional[str] = None
    user_id: Optional[int] = None
    created_at: Optional[datetime] = None
    username: Optional[str] = None


@dataclass
class Subscription(Model):
    user_id: int
    username: Optional[str] = None
    created_at: Optional[datetime] = None


@dataclass
class ChannelStat(Model):
    """One row of a dashboard report: a channel and one number about it."""
    channel_name: Optional[str] = None
    TotalViewsChannel: Optional[float] = None
    AVRVideoDuration: Optional[float] = None

    @property
    def total_views(self):
        return int(self.TotalViewsChannel or 0)

    @property
    def avg_duration_seconds(self):
        return round(float(self.AVRVideoDuration or 0))

    @property
    def avg_duration_text(self):
        return Video.format_seconds(self.avg_duration_seconds)


# ===========================================================================
# Repositories: all the SQL, one class per table
# ===========================================================================
class Repository:
    """Base class. Subclasses set the table, its ID column and its model."""
    table = ""
    pk = ""
    model = Model

    def __init__(self, db):
        self.db = db

    def next_id(self):
        # The tables have no AUTO_INCREMENT, so the app picks the next ID itself.
        # Starts at 0 for an empty table, matching the IDs in the seed data.
        return self.db.query(
            f"SELECT COALESCE(MAX(`{self.pk}`), -1) + 1 AS n FROM `{self.table}`", one=True)["n"]

    def _one(self, sql, params=()):
        return self.model.from_row(self.db.query(sql, params, one=True))

    def _many(self, sql, params=()):
        return [self.model.from_row(r) for r in self.db.query(sql, params)]


class UserRepository(Repository):
    table, pk, model = "users", "user_id", User

    def all(self):
        return self._many("SELECT user_id, username FROM `users` ORDER BY username")

    def all_with_stats(self):
        return self._many("""
            SELECT u.*,
                   (SELECT COUNT(*) FROM channels c   WHERE c.user_id = u.user_id) AS channels,
                   (SELECT COUNT(*) FROM subscribed s WHERE s.user_id = u.user_id) AS subscriptions,
                   (SELECT COUNT(*) FROM video_comment vc WHERE vc.user_id = u.user_id)
                 + (SELECT COUNT(*) FROM post_comment  pc WHERE pc.user_id = u.user_id) AS comments
            FROM `users` u ORDER BY u.user_id
        """)

    def create(self, username, role):
        uid = self.next_id()
        self.db.execute("INSERT INTO `users` (user_id, username, role, created_at) "
                        "VALUES (%s, %s, %s, NOW())", (uid, username, role))
        return uid


class ChannelRepository(Repository):
    table, pk, model = "channels", "channel_id", Channel

    def all_with_stats(self):
        return self._many("""
            SELECT c.*, u.username AS owner,
                   (SELECT COUNT(*) FROM subscribed s WHERE s.channel_id = c.channel_id) AS subscribers,
                   (SELECT COUNT(*) FROM videos v      WHERE v.channel_id = c.channel_id) AS video_count,
                   (SELECT COUNT(*) FROM posts p       WHERE p.channel_id = c.channel_id) AS post_count
            FROM channels c
            LEFT JOIN `users` u ON u.user_id = c.user_id
            ORDER BY c.channel_name
        """)

    def get(self, channel_id):
        return self._one("SELECT c.*, u.username AS owner FROM channels c "
                         "LEFT JOIN `users` u ON u.user_id = c.user_id WHERE c.channel_id = %s",
                         (channel_id,))

    def create(self, user_id, name, description):
        cid = self.next_id()
        self.db.execute("INSERT INTO channels (channel_id, user_id, channel_name, description) "
                        "VALUES (%s, %s, %s, %s)", (cid, user_id, name, description))
        return cid


class SubscriptionRepository(Repository):
    table, model = "subscribed", Subscription   # no primary key, so no next_id()

    def for_channel(self, channel_id):
        return self._many("SELECT s.user_id, u.username, s.created_at FROM subscribed s "
                          "LEFT JOIN `users` u ON u.user_id = s.user_id WHERE s.channel_id = %s "
                          "ORDER BY s.created_at", (channel_id,))

    def exists(self, user_id, channel_id):
        # subscribed has no primary key, so duplicates are checked in code
        return self.db.query("SELECT 1 FROM subscribed WHERE user_id = %s AND channel_id = %s",
                             (user_id, channel_id), one=True) is not None

    def add(self, user_id, channel_id):
        self.db.execute("INSERT INTO subscribed (user_id, channel_id, created_at) "
                        "VALUES (%s, %s, NOW())", (user_id, channel_id))

    def remove(self, user_id, channel_id):
        self.db.execute("DELETE FROM subscribed WHERE user_id = %s AND channel_id = %s",
                        (user_id, channel_id))


class CommentRepository(Repository):
    """Works for both video_comment and post_comment; they have the same shape."""
    model = Comment

    def __init__(self, db, table, pk, item_column):
        super().__init__(db)
        self.table, self.pk, self.item_column = table, pk, item_column

    def for_item(self, item_id):
        return self._many(f"SELECT cm.*, cm.`{self.pk}` AS comment_id, u.username "
                          f"FROM `{self.table}` cm LEFT JOIN `users` u ON u.user_id = cm.user_id "
                          f"WHERE cm.`{self.item_column}` = %s ORDER BY cm.created_at", (item_id,))

    def create(self, item_id, user_id, title, body):
        self.db.execute(f"INSERT INTO `{self.table}` (`{self.pk}`, title, body, user_id, "
                        f"`{self.item_column}`, created_at) VALUES (%s, %s, %s, %s, %s, NOW())",
                        (self.next_id(), title, body, user_id, item_id))


class ContentRepository(Repository):
    """Shared code for videos and posts: both belong to a channel and have comments."""
    comment_table = ""
    comment_pk = ""

    def __init__(self, db):
        super().__init__(db)
        self.comments = CommentRepository(db, self.comment_table, self.comment_pk, self.pk)

    def _comment_count_sql(self):
        return (f"(SELECT COUNT(*) FROM `{self.comment_table}` cm "
                f"WHERE cm.`{self.pk}` = i.`{self.pk}`) AS comments")

    def get(self, item_id):
        return self._one(f"SELECT i.*, c.channel_name, {self._comment_count_sql()} "
                         f"FROM `{self.table}` i LEFT JOIN channels c ON c.channel_id = i.channel_id "
                         f"WHERE i.`{self.pk}` = %s", (item_id,))

    def for_channel(self, channel_id):
        return self._many(f"SELECT i.*, {self._comment_count_sql()} FROM `{self.table}` i "
                          f"WHERE i.channel_id = %s ORDER BY i.created_at DESC, i.`{self.pk}` DESC",
                          (channel_id,))


class VideoRepository(ContentRepository):
    table, pk, model = "videos", "video_id", Video
    comment_table, comment_pk = "video_comment", "video_comment_id"

    def create(self, channel_id, title, url, duration):
        self.db.execute("INSERT INTO videos (video_id, view_count, duration, title, URL, channel_id, "
                        "created_at) VALUES (%s, 0, %s, %s, %s, %s, NOW())",
                        (self.next_id(), duration, title, url, channel_id))

    def add_view(self, video_id):
        self.db.execute("UPDATE videos SET view_count = view_count + 1 WHERE video_id = %s",
                        (video_id,))


class PostRepository(ContentRepository):
    table, pk, model = "posts", "post_id", Post
    comment_table, comment_pk = "post_comment", "post_comment_id"

    def create(self, channel_id, title, body, status):
        self.db.execute("INSERT INTO posts (post_id, title, body, channel_id, status, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, NOW())",
                        (self.next_id(), title, body, channel_id, status))


class DashboardRepository(Repository):
    """Read-only reports for the admin dashboard."""
    model = ChannelStat

    def total_views_per_channel(self):
        # INNER JOIN: channels with no videos are left out (use LEFT JOIN to include them)
        return self._many("""
            SELECT c.channel_name, SUM(v.view_count) AS TotalViewsChannel
            FROM channels c
            INNER JOIN videos v ON c.channel_id = v.channel_id
            GROUP BY c.channel_id, c.channel_name
            ORDER BY TotalViewsChannel DESC
        """)

    def avg_duration_per_channel(self):
        # Average video duration for each creator, in seconds
        return self._many("""
            SELECT c.channel_name, AVG(v.duration) AS AVRVideoDuration
            FROM channels c
            INNER JOIN videos v ON c.channel_id = v.channel_id
            GROUP BY c.channel_id, c.channel_name
            ORDER BY AVRVideoDuration DESC
        """)

    def videos_uploaded_in_month(self, month):
        """month is 'YYYY-MM', e.g. '2026-03'."""
        row = self.db.query("SELECT COUNT(v.video_id) AS VideosUploaded "
                            "FROM videos v WHERE v.created_at LIKE %s",
                            (f"{month}%",), one=True)
        return row["VideosUploaded"] if row else 0


# ===========================================================================
# The web app
# ===========================================================================
class YouTubeApp:
    def __init__(self, db, secret_key="change-me"):
        self.db = db
        self.users = UserRepository(db)
        self.channels = ChannelRepository(db)
        self.subscriptions = SubscriptionRepository(db)
        self.videos = VideoRepository(db)
        self.posts = PostRepository(db)
        self.dashboard = DashboardRepository(db)
        # video and post pages share one set of methods, chosen by "kind"
        self.content = {"video": self.videos, "post": self.posts}

        self.flask = Flask(__name__)
        self.flask.secret_key = secret_key          # needed for flash messages
        self.flask.jinja_loader = DictLoader(TEMPLATES)
        self._register_routes()

    def _register_routes(self):
        add = self.flask.add_url_rule
        add("/", "index", self.index)
        add("/channel/new", "new_channel", self.new_channel, methods=["GET", "POST"])
        add("/channel/<int:channel_id>", "channel", self.channel)
        add("/channel/<int:channel_id>/subscribe", "subscribe", self.subscribe, methods=["POST"])
        add("/channel/<int:channel_id>/unsubscribe/<int:user_id>", "unsubscribe",
            self.unsubscribe, methods=["POST"])
        add("/channel/<int:channel_id>/video", "add_video", self.add_video, methods=["POST"])
        add("/channel/<int:channel_id>/post", "add_post", self.add_post, methods=["POST"])
        add("/video/<int:video_id>", "video", self.video, methods=["GET", "POST"])
        add("/post/<int:post_id>", "post", self.post, methods=["GET", "POST"])
        add("/users", "users", self.users_page, methods=["GET", "POST"])
        add("/admin", "admin", self.admin_dashboard)

    def _error(self, e):
        flash(self.db.friendly_error(e), "err")

    def run(self, **kwargs):
        self.flask.run(**kwargs)

    # ---- Channels ---------------------------------------------------------
    def index(self):
        channels = []
        try:
            channels = self.channels.all_with_stats()
        except Error as e:
            self._error(e)
        return render_template("index.html", channels=channels)

    def new_channel(self):
        if request.method == "POST":
            name = request.form.get("channel_name", "").strip()
            owner = request.form.get("user_id")
            if not name or not owner:
                flash("Channel name and owner are required.", "err")
                return redirect(url_for("new_channel"))
            try:
                cid = self.channels.create(owner, name,
                                           request.form.get("description", "").strip() or None)
                flash("Channel created.", "ok")
                return redirect(url_for("channel", channel_id=cid))
            except Error as e:
                self._error(e)
                return redirect(url_for("new_channel"))
        users = []
        try:
            users = self.users.all()
        except Error as e:
            self._error(e)
        return render_template("new_channel.html", users=users)

    def channel(self, channel_id):
        try:
            ch = self.channels.get(channel_id)
            if not ch:
                abort(404)
            videos = self.videos.for_channel(channel_id)
            posts = self.posts.for_channel(channel_id)
            subs = self.subscriptions.for_channel(channel_id)
            users = self.users.all()
        except Error as e:
            self._error(e)
            return redirect(url_for("index"))
        return render_template("channel.html", ch=ch, videos=videos, posts=posts,
                               subs=subs, users=users, statuses=Post.STATUSES)

    def subscribe(self, channel_id):
        user_id = request.form.get("user_id")
        try:
            ch = self.channels.get(channel_id)
            if not ch or not user_id:
                flash("Choose a user.", "err")
            elif str(ch.user_id) == user_id:
                flash("Users can't subscribe to their own channel.", "err")
            elif self.subscriptions.exists(user_id, channel_id):
                flash("That user is already subscribed.", "err")
            else:
                self.subscriptions.add(user_id, channel_id)
                flash("Subscribed.", "ok")
        except Error as e:
            self._error(e)
        return redirect(url_for("channel", channel_id=channel_id))

    def unsubscribe(self, channel_id, user_id):
        try:
            self.subscriptions.remove(user_id, channel_id)
            flash("Unsubscribed.", "ok")
        except Error as e:
            self._error(e)
        return redirect(url_for("channel", channel_id=channel_id))

    def add_video(self, channel_id):
        title = request.form.get("title", "").strip()
        url = request.form.get("URL", "").strip()
        if not title or not url:
            flash("Video title and URL are required.", "err")
            return redirect(url_for("channel", channel_id=channel_id))
        try:
            duration = Video.parse_duration(request.form.get("duration", ""))
        except ValueError as e:
            flash(str(e), "err")
            return redirect(url_for("channel", channel_id=channel_id))
        try:
            self.videos.create(channel_id, title, url, duration)
            flash("Video added.", "ok")
        except Error as e:
            self._error(e)
        return redirect(url_for("channel", channel_id=channel_id))

    def add_post(self, channel_id):
        title = request.form.get("title", "").strip()
        status = request.form.get("status", "published")
        if status not in Post.STATUSES:
            status = "published"
        if not title:
            flash("Post title is required.", "err")
        else:
            try:
                self.posts.create(channel_id, title,
                                  request.form.get("body", "").strip() or None, status)
                flash("Post added.", "ok")
            except Error as e:
                self._error(e)
        return redirect(url_for("channel", channel_id=channel_id))

    # ---- Videos and posts with comments -----------------------------------
    def video(self, video_id):
        if request.method == "POST":
            return self._add_comment("video", video_id)
        try:
            self.videos.add_view(video_id)       # each page visit counts as a view
        except Error as e:
            self._error(e)
        return self._show_item("video", video_id)

    def post(self, post_id):
        if request.method == "POST":
            return self._add_comment("post", post_id)
        return self._show_item("post", post_id)

    def _show_item(self, kind, item_id):
        repo = self.content[kind]
        try:
            item = repo.get(item_id)
            if not item:
                abort(404)
            comments = repo.comments.for_item(item_id)
            users = self.users.all()
        except Error as e:
            self._error(e)
            return redirect(url_for("index"))
        return render_template("item.html", item=item, comments=comments, users=users)

    def _add_comment(self, kind, item_id):
        repo = self.content[kind]
        user_id = request.form.get("user_id")
        body = request.form.get("body", "").strip()
        if not user_id or not body:
            flash("Choose a user and write a comment.", "err")
        else:
            try:
                repo.comments.create(item_id, user_id,
                                     request.form.get("title", "").strip() or None, body)
                flash("Comment added.", "ok")
            except Error as e:
                self._error(e)
        return redirect(url_for(kind, **{repo.pk: item_id}))

    # ---- Users ------------------------------------------------------------
    def users_page(self):
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            role = request.form.get("role", "member")
            if role not in User.ROLES:
                role = "member"
            if not username:
                flash("Username is required.", "err")
            else:
                try:
                    self.users.create(username, role)
                    flash("User added.", "ok")
                except Error as e:
                    self._error(e)
            return redirect(url_for("users"))

        rows = []
        try:
            rows = self.users.all_with_stats()
        except Error as e:
            self._error(e)
        return render_template("users.html", rows=rows, roles=User.ROLES)

    # ---- Admin dashboard --------------------------------------------------
    def admin_dashboard(self):
        month = request.args.get("month", "")
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            month = datetime.now().strftime("%Y-%m")   # default: this month
        views, durations, uploads = [], [], 0
        try:
            views = self.dashboard.total_views_per_channel()
            durations = self.dashboard.avg_duration_per_channel()
            uploads = self.dashboard.videos_uploaded_in_month(month)
        except Error as e:
            self._error(e)
        return render_template("admin.html", views=views, durations=durations,
                               uploads=uploads, month=month,
                               max_views=max([v.total_views for v in views] or [0]) or 1,
                               max_duration=max([d.avg_duration_seconds for d in durations] or [0]) or 1)


# ===========================================================================
# HTML templates (kept in this file so there's only one file to run)
# ===========================================================================
TEMPLATES = {
"base.html": """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}Channels{% endblock %} · YouTube DB</title>
  <style>
    :root { --bg:#f7f7f8; --card:#fff; --ink:#18181b; --muted:#6b6b76; --line:#e4e4e8;
            --accent:#d32f2f; --ok:#e6f4ea; --okink:#1e6b34; --err:#fdecec; --errink:#9b1c1c; }
    * { box-sizing:border-box; }
    body { margin:0; font-family:system-ui, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); }
    nav { background:#fff; border-bottom:1px solid var(--line); padding:0 24px; display:flex; gap:4px; align-items:center; }
    nav a { color:var(--muted); text-decoration:none; padding:14px 12px; }
    nav a.brand { color:var(--ink); font-weight:700; margin-right:10px; }
    nav a.brand span { color:var(--accent); }
    nav a:hover, nav a.active { color:var(--ink); }
    main { max-width:1000px; margin:28px auto; padding:0 20px; }
    h1 { margin:0 0 6px; font-size:26px; }
    h2 { font-size:18px; margin:0 0 14px; }
    .sub { color:var(--muted); margin:0 0 22px; }
    a { color:inherit; }
    .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:20px; margin-bottom:22px; }
    .cards { display:grid; grid-template-columns:repeat(auto-fill, minmax(280px,1fr)); gap:16px; }
    .channel-card { text-decoration:none; display:block; }
    .channel-card:hover { border-color:#c8c8cf; }
    .channel-card h3 { margin:0 0 4px; font-size:17px; }
    .meta { color:var(--muted); font-size:13px; }
    .row { display:flex; justify-content:space-between; align-items:center; gap:12px;
           padding:10px 0; border-bottom:1px solid var(--line); }
    .row:last-child { border-bottom:0; }
    .two { display:grid; grid-template-columns:1fr 1fr; gap:22px; }
    @media (max-width:760px) { .two { grid-template-columns:1fr; } }
    form.stack { display:grid; gap:10px; }
    label { display:flex; flex-direction:column; gap:4px; font-size:13px; color:var(--muted); }
    input, select, textarea { font:inherit; font-size:15px; color:var(--ink); padding:8px 10px;
                              border:1px solid var(--line); border-radius:6px; background:#fff; }
    textarea { min-height:80px; resize:vertical; }
    button { font:inherit; font-size:15px; padding:9px 16px; border:0; border-radius:6px;
             background:var(--accent); color:#fff; cursor:pointer; justify-self:start; }
    button.small { font-size:12px; padding:4px 9px; background:transparent; color:var(--muted); border:1px solid var(--line); }
    .inline { display:flex; gap:8px; flex-wrap:wrap; }
    .msg { padding:11px 14px; border-radius:6px; margin-bottom:16px; }
    .ok { background:var(--ok); color:var(--okink); } .err { background:var(--err); color:var(--errink); }
    .badge { font-size:12px; padding:2px 8px; border-radius:20px; background:#eee; color:#444; }
    .badge.published { background:var(--ok); color:var(--okink); }
    .badge.draft { background:#fff4d6; color:#7a5b12; }
    .comment { padding:12px 0; border-bottom:1px solid var(--line); }
    .comment:last-child { border-bottom:0; }
    .comment b { font-size:14px; }
    .comment p { margin:4px 0 0; }
    .empty { color:var(--muted); margin:0; }
    table { width:100%; border-collapse:collapse; font-size:14px; }
    th, td { text-align:left; padding:9px 8px; border-bottom:1px solid var(--line); }
    th { color:var(--muted); font-size:12px; text-transform:uppercase; }
    td.num, th.num { text-align:right; white-space:nowrap; }
    .bar { height:8px; border-radius:4px; background:var(--accent); min-width:2px; }
    td.barcell { width:45%; }
    .big { font-size:40px; font-weight:700; margin:4px 0 0; }
  </style>
</head>
<body>
  <nav>
    <a class="brand" href="{{ url_for('index') }}"><span>▶</span> YouTube DB</a>
    <a href="{{ url_for('index') }}" class="{{ 'active' if request.endpoint == 'index' }}">Channels</a>
    <a href="{{ url_for('users') }}" class="{{ 'active' if request.endpoint == 'users' }}">Users</a>
    <a href="{{ url_for('admin') }}" class="{{ 'active' if request.endpoint == 'admin' }}">Admin dashboard</a>
  </nav>
  <main>
    {% for category, message in get_flashed_messages(with_categories=true) %}
      <div class="msg {{ category }}">{{ message }}</div>
    {% endfor %}
    {% block content %}{% endblock %}
  </main>
</body>
</html>""",

"index.html": """{% extends "base.html" %}
{% block content %}
<div class="row" style="border:0;padding:0 0 18px">
  <h1>Channels</h1>
  <a href="{{ url_for('new_channel') }}"><button>New channel</button></a>
</div>
{% if channels %}
<div class="cards">
  {% for c in channels %}
  <a class="card channel-card" href="{{ url_for('channel', channel_id=c.channel_id) }}">
    <h3>{{ c.channel_name or 'Untitled channel' }}</h3>
    <div class="meta">by {{ c.owner or 'unknown user' }}</div>
    <p>{{ c.description or '' }}</p>
    <div class="meta">{{ c.subscribers }} subscribers · {{ c.video_count }} videos · {{ c.post_count }} posts</div>
  </a>
  {% endfor %}
</div>
{% else %}<p class="empty">No channels yet.</p>{% endif %}
{% endblock %}""",

"new_channel.html": """{% extends "base.html" %}
{% block title %}New channel{% endblock %}
{% block content %}
<h1>New channel</h1>
<p class="sub">Every channel belongs to a user.</p>
<div class="card">
  <form method="post" class="stack">
    <label>Owner
      <select name="user_id" required>
        <option value="">Choose a user…</option>
        {% for u in users %}<option value="{{ u.user_id }}">{{ u.username }}</option>{% endfor %}
      </select>
    </label>
    <label>Channel name <input name="channel_name" maxlength="255" required></label>
    <label>Description <textarea name="description"></textarea></label>
    <button type="submit">Create channel</button>
  </form>
</div>
{% endblock %}""",

"channel.html": """{% extends "base.html" %}
{% block title %}{{ ch.channel_name }}{% endblock %}
{% block content %}
<h1>{{ ch.channel_name or 'Untitled channel' }}</h1>
<p class="sub">by {{ ch.owner or 'unknown user' }}{% if ch.description %} · {{ ch.description }}{% endif %}</p>

<div class="two">
  <div class="card">
    <h2>Videos ({{ videos | length }})</h2>
    {% for v in videos %}
    <div class="row">
      <div><a href="{{ url_for('video', video_id=v.video_id) }}">{{ v.title }}</a>
        <div class="meta">{{ v.duration_text }} · {{ v.view_count }} views · {{ v.comments }} comments
          {% if v.created_at %} · {{ v.created_at }}{% endif %}</div></div>
    </div>
    {% else %}<p class="empty">No videos yet.</p>{% endfor %}
  </div>

  <div class="card">
    <h2>Posts ({{ posts | length }})</h2>
    {% for p in posts %}
    <div class="row">
      <div><a href="{{ url_for('post', post_id=p.post_id) }}">{{ p.title }}</a>
        <div class="meta">{% if p.created_at %}{{ p.created_at }} · {% endif %}{{ p.comments }} comments</div></div>
      {% if p.status %}<span class="badge {{ p.status }}">{{ p.status }}</span>{% endif %}
    </div>
    {% else %}<p class="empty">No posts yet.</p>{% endfor %}
  </div>
</div>

<div class="card">
  <h2>Subscribers ({{ subs | length }})</h2>
  {% for s in subs %}
  <div class="row">
    <div>{{ s.username or 'unknown user' }} <span class="meta">since {{ s.created_at or '?' }}</span></div>
    <form method="post" action="{{ url_for('unsubscribe', channel_id=ch.channel_id, user_id=s.user_id) }}">
      <button class="small">Unsubscribe</button>
    </form>
  </div>
  {% else %}<p class="empty">No subscribers yet.</p>{% endfor %}
  <form method="post" action="{{ url_for('subscribe', channel_id=ch.channel_id) }}" class="inline" style="margin-top:14px">
    <select name="user_id" required>
      <option value="">Choose a user…</option>
      {% for u in users %}<option value="{{ u.user_id }}">{{ u.username }}</option>{% endfor %}
    </select>
    <button type="submit">Subscribe</button>
  </form>
</div>

<div class="two">
  <div class="card">
    <h2>Add a video</h2>
    <form method="post" action="{{ url_for('add_video', channel_id=ch.channel_id) }}" class="stack">
      <label>Title <input name="title" maxlength="255" required></label>
      <label>URL <input name="URL" type="url" maxlength="1000" required placeholder="https://"></label>
      <label>Duration (seconds, m:ss or h:mm:ss)
        <input name="duration" required placeholder="4:05" pattern="\\d+(:\\d{1,2}){0,2}"></label>
      <button type="submit">Add video</button>
    </form>
  </div>
  <div class="card">
    <h2>Add a post</h2>
    <form method="post" action="{{ url_for('add_post', channel_id=ch.channel_id) }}" class="stack">
      <label>Title <input name="title" maxlength="255" required></label>
      <label>Body <textarea name="body"></textarea></label>
      <label>Status
        <select name="status">{% for st in statuses %}<option>{{ st }}</option>{% endfor %}</select>
      </label>
      <button type="submit">Add post</button>
    </form>
  </div>
</div>
{% endblock %}""",

"item.html": """{% extends "base.html" %}
{% block title %}{{ item.title }}{% endblock %}
{% block content %}
<p class="meta">
  {% if item.channel_name %}<a href="{{ url_for('channel', channel_id=item.channel_id) }}">← {{ item.channel_name }}</a>
  {% else %}<a href="{{ url_for('index') }}">← All channels</a> (this {{ item.kind }}'s channel doesn't exist){% endif %}
</p>
<h1>{{ item.title }}</h1>
<p class="sub">
  {{ 'Video' if item.kind == 'video' else 'Post' }}{% if item.created_at %} · {{ item.created_at }}{% endif %}
  {% if item.kind == 'video' %} · {{ item.duration_text }} · {{ item.view_count }} views{% endif %}
  {% if item.kind == 'post' and item.status %} · <span class="badge {{ item.status }}">{{ item.status }}</span>{% endif %}
</p>

<div class="card">
  {% if item.kind == 'video' %}
    <a href="{{ item.URL }}" target="_blank" rel="noopener">{{ item.URL }}</a>
  {% else %}
    <p style="margin:0">{{ item.body or 'No content.' }}</p>
  {% endif %}
</div>

<div class="card">
  <h2>Comments ({{ comments | length }})</h2>
  {% for c in comments %}
  <div class="comment">
    <b>{{ c.username or 'unknown user' }}</b> <span class="meta">{{ c.created_at or '' }}</span>
    {% if c.title %}<div><i>{{ c.title }}</i></div>{% endif %}
    <p>{{ c.body }}</p>
  </div>
  {% else %}<p class="empty">No comments yet.</p>{% endfor %}
</div>

<div class="card">
  <h2>Add a comment</h2>
  <form method="post" class="stack">
    <label>Comment as
      <select name="user_id" required>
        <option value="">Choose a user…</option>
        {% for u in users %}<option value="{{ u.user_id }}">{{ u.username }}</option>{% endfor %}
      </select>
    </label>
    <label>Title (optional) <input name="title" maxlength="255"></label>
    <label>Comment <textarea name="body" required></textarea></label>
    <button type="submit">Post comment</button>
  </form>
</div>
{% endblock %}""",

"users.html": """{% extends "base.html" %}
{% block title %}Users{% endblock %}
{% block content %}
<h1>Users</h1>
<p class="sub">{{ rows | length }} users</p>
<div class="card">
  <h2>Add a user</h2>
  <form method="post" class="inline">
    <input name="username" placeholder="Username" maxlength="255" required>
    <select name="role">{% for r in roles %}<option>{{ r }}</option>{% endfor %}</select>
    <button type="submit">Add user</button>
  </form>
</div>
<div class="card">
  <table>
    <tr><th>ID</th><th>Username</th><th>Role</th><th>Joined</th><th>Channels</th><th>Subscriptions</th><th>Comments</th></tr>
    {% for u in rows %}
    <tr><td>{{ u.user_id }}</td><td>{{ u.username }}</td><td>{{ u.role or '' }}</td>
        <td>{{ u.created_at or '' }}</td><td>{{ u.channels }}</td><td>{{ u.subscriptions }}</td><td>{{ u.comments }}</td></tr>
    {% endfor %}
  </table>
</div>
{% endblock %}""",

"admin.html": """{% extends "base.html" %}
{% block title %}Admin dashboard{% endblock %}
{% block content %}
<h1>Admin dashboard</h1>
<p class="sub">Channel statistics. Channels with no videos aren't included.</p>

<div class="card">
  <h2>Videos uploaded in a month</h2>
  <form method="get" class="inline">
    <input type="month" name="month" value="{{ month }}">
    <button type="submit">Show</button>
  </form>
  <p class="big">{{ uploads }}</p>
  <p class="meta">video{{ '' if uploads == 1 else 's' }} uploaded in {{ month }}</p>
</div>

<div class="two">
  <div class="card">
    <h2>Total views per channel</h2>
    {% if views %}
    <table>
      <tr><th>Channel</th><th></th><th class="num">Views</th></tr>
      {% for r in views %}
      <tr><td>{{ r.channel_name }}</td>
          <td class="barcell"><div class="bar" style="width:{{ (100 * r.total_views / max_views) | round(1) }}%"></div></td>
          <td class="num">{{ '{:,}'.format(r.total_views) }}</td></tr>
      {% endfor %}
    </table>
    {% else %}<p class="empty">No videos yet.</p>{% endif %}
  </div>

  <div class="card">
    <h2>Average video length per channel</h2>
    {% if durations %}
    <table>
      <tr><th>Channel</th><th></th><th class="num">Avg length</th></tr>
      {% for r in durations %}
      <tr><td>{{ r.channel_name }}</td>
          <td class="barcell"><div class="bar" style="width:{{ (100 * r.avg_duration_seconds / max_duration) | round(1) }}%"></div></td>
          <td class="num">{{ r.avg_duration_text }} <span class="meta">({{ r.avg_duration_seconds }}s)</span></td></tr>
      {% endfor %}
    </table>
    {% else %}<p class="empty">No videos yet.</p>{% endif %}
  </div>
</div>
{% endblock %}""",
}


# ---- Database settings: change the password to yours ----
DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "YOUR_PASSWORD_HERE",
    "database": "youtube",
}

if __name__ == "__main__":
    YouTubeApp(Database(**DB_CONFIG)).run(debug=True)
