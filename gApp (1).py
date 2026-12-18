"""
Simple front end for the `youtube` MySQL database (Flask).

Pages:
  /                 All channels with subscriber / video / post counts
  /channel/<id>     A channel's videos, posts and subscribers (+ forms to add)
  /video/<id>       A video and its comments (+ comment form)
  /post/<id>        A post and its comments (+ comment form)
  /users            All users (+ form to add a user)

Setup (once, in a terminal opened in this folder):
    py -m pip install flask mysql-connector-python

Run:
    py youtube_app.py
Then open http://127.0.0.1:5000
"""

from flask import Flask, request, redirect, url_for, render_template, flash, abort
from jinja2 import DictLoader
import mysql.connector
from mysql.connector import Error, errorcode

# ---- Database settings: change the password to yours ----
DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "YOUR_ROOT_PASSWORD",
    "database": "youtube",
}

app = Flask(__name__)
app.secret_key = "change-me"  # needed for flash messages

POST_STATUSES = ["published", "draft", "archived"]


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------
def query(sql, params=(), one=False):
    """Run a SELECT and return rows as dictionaries."""
    conn = mysql.connector.connect(**DB_CONFIG)
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall()
        return (rows[0] if rows else None) if one else rows
    finally:
        conn.close()


def execute(sql, params=()):
    """Run an INSERT / UPDATE / DELETE and commit it."""
    conn = mysql.connector.connect(**DB_CONFIG)
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


# The tables have no AUTO_INCREMENT, so the app picks the next ID itself.
ID_COLUMNS = {"users": "user_id", "channels": "channel_id", "videos": "video_id",
              "posts": "post_id", "video_comment": "video_comment_id",
              "post_comment": "post_comment_id"}


def next_id(table):
    col = ID_COLUMNS[table]  # only known table names, never user input
    return query(f"SELECT COALESCE(MAX({col}), 0) + 1 AS n FROM `{table}`", one=True)["n"]


def friendly_error(e):
    if e.errno == errorcode.ER_DUP_ENTRY:
        return "Someone else saved at the same moment. Please try again."
    if e.errno == errorcode.ER_NO_REFERENCED_ROW_2:
        return "The selected user, channel, video or post doesn't exist."
    if e.errno == errorcode.ER_ACCESS_DENIED_ERROR:
        return "MySQL rejected the username or password. Check DB_CONFIG in youtube_app.py."
    if e.errno == errorcode.ER_BAD_DB_ERROR:
        return "The youtube database doesn't exist. Run your schema script in Workbench first."
    if e.errno == 2003:
        return "Can't reach MySQL. Make sure the MySQL84 service is running (services.msc)."
    return f"Database error: {e}"


def all_users():
    return query("SELECT user_id, username FROM `users` ORDER BY username")


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    channels = []
    try:
        channels = query("""
            SELECT c.channel_id, c.channel_name, c.description, u.username AS owner,
                   (SELECT COUNT(*) FROM subscribed s WHERE s.channel_id = c.channel_id) AS subscribers,
                   (SELECT COUNT(*) FROM videos v      WHERE v.channel_id = c.channel_id) AS videos,
                   (SELECT COUNT(*) FROM posts p       WHERE p.channel_id = c.channel_id) AS posts
            FROM channels c
            JOIN `users` u ON u.user_id = c.user_id
            ORDER BY c.channel_name
        """)
    except Error as e:
        flash(friendly_error(e), "err")
    return render_template("index.html", channels=channels)


@app.route("/channel/new", methods=["GET", "POST"])
def new_channel():
    if request.method == "POST":
        name = request.form.get("channel_name", "").strip()
        owner = request.form.get("user_id")
        if not name or not owner:
            flash("Channel name and owner are required.", "err")
            return redirect(url_for("new_channel"))
        try:
            cid = next_id("channels")
            execute("INSERT INTO channels (channel_id, user_id, channel_name, description) "
                    "VALUES (%s, %s, %s, %s)",
                    (cid, owner, name, request.form.get("description", "").strip() or None))
            flash("Channel created.", "ok")
            return redirect(url_for("channel", channel_id=cid))
        except Error as e:
            flash(friendly_error(e), "err")
            return redirect(url_for("new_channel"))
    try:
        users = all_users()
    except Error as e:
        flash(friendly_error(e), "err")
        users = []
    return render_template("new_channel.html", users=users)


@app.route("/channel/<int:channel_id>")
def channel(channel_id):
    try:
        ch = query("SELECT c.*, u.username AS owner FROM channels c "
                   "JOIN `users` u ON u.user_id = c.user_id WHERE c.channel_id = %s",
                   (channel_id,), one=True)
        if not ch:
            abort(404)
        videos = query("""SELECT v.*, (SELECT COUNT(*) FROM video_comment vc WHERE vc.video_id = v.video_id) AS comments
                          FROM videos v WHERE v.channel_id = %s ORDER BY v.created_at DESC""", (channel_id,))
        posts = query("""SELECT p.*, (SELECT COUNT(*) FROM post_comment pc WHERE pc.post_id = p.post_id) AS comments
                         FROM posts p WHERE p.channel_id = %s ORDER BY p.created_at DESC""", (channel_id,))
        subs = query("SELECT u.user_id, u.username, s.created_at FROM subscribed s "
                     "JOIN `users` u ON u.user_id = s.user_id WHERE s.channel_id = %s "
                     "ORDER BY s.created_at", (channel_id,))
        users = all_users()
    except Error as e:
        flash(friendly_error(e), "err")
        return redirect(url_for("index"))
    return render_template("channel.html", ch=ch, videos=videos, posts=posts,
                           subs=subs, users=users, statuses=POST_STATUSES)


@app.route("/channel/<int:channel_id>/subscribe", methods=["POST"])
def subscribe(channel_id):
    user_id = request.form.get("user_id")
    try:
        ch = query("SELECT user_id FROM channels WHERE channel_id = %s", (channel_id,), one=True)
        if not ch or not user_id:
            flash("Choose a user.", "err")
        elif str(ch["user_id"]) == user_id:
            flash("Users can't subscribe to their own channel.", "err")
        # subscribed has no primary key, so check for duplicates in code
        elif query("SELECT 1 FROM subscribed WHERE user_id = %s AND channel_id = %s",
                   (user_id, channel_id), one=True):
            flash("That user is already subscribed.", "err")
        else:
            execute("INSERT INTO subscribed (user_id, channel_id, created_at) VALUES (%s, %s, NOW())",
                    (user_id, channel_id))
            flash("Subscribed.", "ok")
    except Error as e:
        flash(friendly_error(e), "err")
    return redirect(url_for("channel", channel_id=channel_id))


@app.route("/channel/<int:channel_id>/unsubscribe/<int:user_id>", methods=["POST"])
def unsubscribe(channel_id, user_id):
    try:
        execute("DELETE FROM subscribed WHERE user_id = %s AND channel_id = %s", (user_id, channel_id))
        flash("Unsubscribed.", "ok")
    except Error as e:
        flash(friendly_error(e), "err")
    return redirect(url_for("channel", channel_id=channel_id))


@app.route("/channel/<int:channel_id>/video", methods=["POST"])
def add_video(channel_id):
    title = request.form.get("title", "").strip()
    url = request.form.get("URL", "").strip()
    if not title or not url:
        flash("Video title and URL are required.", "err")
    else:
        try:
            execute("INSERT INTO videos (video_id, title, URL, channel_id, created_at) "
                    "VALUES (%s, %s, %s, %s, NOW())", (next_id("videos"), title, url, channel_id))
            flash("Video added.", "ok")
        except Error as e:
            flash(friendly_error(e), "err")
    return redirect(url_for("channel", channel_id=channel_id))


@app.route("/channel/<int:channel_id>/post", methods=["POST"])
def add_post(channel_id):
    title = request.form.get("title", "").strip()
    status = request.form.get("status", "published")
    if status not in POST_STATUSES:
        status = "published"
    if not title:
        flash("Post title is required.", "err")
    else:
        try:
            execute("INSERT INTO posts (post_id, title, body, channel_id, status, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, NOW())",
                    (next_id("posts"), title, request.form.get("body", "").strip() or None,
                     channel_id, status))
            flash("Post added.", "ok")
        except Error as e:
            flash(friendly_error(e), "err")
    return redirect(url_for("channel", channel_id=channel_id))


# ---------------------------------------------------------------------------
# Videos and posts with comments (same layout, so shared code)
# ---------------------------------------------------------------------------
ITEMS = {
    "video": {"table": "videos", "pk": "video_id", "comments": "video_comment",
              "comment_pk": "video_comment_id"},
    "post": {"table": "posts", "pk": "post_id", "comments": "post_comment",
             "comment_pk": "post_comment_id"},
}


def show_item(kind, item_id):
    cfg = ITEMS[kind]
    try:
        item = query(f"SELECT i.*, c.channel_name FROM {cfg['table']} i "
                     f"JOIN channels c ON c.channel_id = i.channel_id WHERE i.{cfg['pk']} = %s",
                     (item_id,), one=True)
        if not item:
            abort(404)
        comments = query(f"SELECT cm.*, u.username FROM {cfg['comments']} cm "
                         f"JOIN `users` u ON u.user_id = cm.user_id "
                         f"WHERE cm.{cfg['pk']} = %s ORDER BY cm.created_at", (item_id,))
        users = all_users()
    except Error as e:
        flash(friendly_error(e), "err")
        return redirect(url_for("index"))
    return render_template("item.html", kind=kind, item=item, comments=comments, users=users)


def add_comment(kind, item_id):
    cfg = ITEMS[kind]
    user_id = request.form.get("user_id")
    body = request.form.get("body", "").strip()
    if not user_id or not body:
        flash("Choose a user and write a comment.", "err")
    else:
        try:
            execute(f"INSERT INTO {cfg['comments']} ({cfg['comment_pk']}, title, body, user_id, {cfg['pk']}, created_at) "
                    f"VALUES (%s, %s, %s, %s, %s, NOW())",
                    (next_id(cfg["comments"]), request.form.get("title", "").strip() or None,
                     body, user_id, item_id))
            flash("Comment added.", "ok")
        except Error as e:
            flash(friendly_error(e), "err")
    return redirect(url_for(kind, **{cfg["pk"]: item_id}))


@app.route("/video/<int:video_id>", methods=["GET", "POST"])
def video(video_id):
    return add_comment("video", video_id) if request.method == "POST" else show_item("video", video_id)


@app.route("/post/<int:post_id>", methods=["GET", "POST"])
def post(post_id):
    return add_comment("post", post_id) if request.method == "POST" else show_item("post", post_id)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------
@app.route("/users", methods=["GET", "POST"])
def users():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        role = request.form.get("role", "member")
        if role not in ("admin", "moderator", "member"):
            role = "member"
        if not username:
            flash("Username is required.", "err")
        else:
            try:
                execute("INSERT INTO `users` (user_id, username, role, created_at) VALUES (%s, %s, %s, NOW())",
                        (next_id("users"), username, role))
                flash("User added.", "ok")
            except Error as e:
                flash(friendly_error(e), "err")
        return redirect(url_for("users"))

    rows = []
    try:
        rows = query("""
            SELECT u.*,
                   (SELECT COUNT(*) FROM channels c   WHERE c.user_id = u.user_id) AS channels,
                   (SELECT COUNT(*) FROM subscribed s WHERE s.user_id = u.user_id) AS subscriptions,
                   (SELECT COUNT(*) FROM video_comment vc WHERE vc.user_id = u.user_id)
                 + (SELECT COUNT(*) FROM post_comment  pc WHERE pc.user_id = u.user_id) AS comments
            FROM `users` u ORDER BY u.user_id
        """)
    except Error as e:
        flash(friendly_error(e), "err")
    return render_template("users.html", rows=rows)


# ---------------------------------------------------------------------------
# HTML templates (kept in this file so there's only one file to run)
# ---------------------------------------------------------------------------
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
  </style>
</head>
<body>
  <nav>
    <a class="brand" href="{{ url_for('index') }}"><span>▶</span> YouTube DB</a>
    <a href="{{ url_for('index') }}" class="{{ 'active' if request.endpoint == 'index' }}">Channels</a>
    <a href="{{ url_for('users') }}" class="{{ 'active' if request.endpoint == 'users' }}">Users</a>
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
    <h3>{{ c.channel_name }}</h3>
    <div class="meta">by {{ c.owner }}</div>
    <p>{{ c.description or '' }}</p>
    <div class="meta">{{ c.subscribers }} subscribers · {{ c.videos }} videos · {{ c.posts }} posts</div>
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
<h1>{{ ch.channel_name }}</h1>
<p class="sub">by {{ ch.owner }}{% if ch.description %} · {{ ch.description }}{% endif %}</p>

<div class="two">
  <div class="card">
    <h2>Videos ({{ videos | length }})</h2>
    {% for v in videos %}
    <div class="row">
      <div><a href="{{ url_for('video', video_id=v.video_id) }}">{{ v.title }}</a>
        <div class="meta">{{ v.created_at or '' }} · {{ v.comments }} comments</div></div>
    </div>
    {% else %}<p class="empty">No videos yet.</p>{% endfor %}
  </div>

  <div class="card">
    <h2>Posts ({{ posts | length }})</h2>
    {% for p in posts %}
    <div class="row">
      <div><a href="{{ url_for('post', post_id=p.post_id) }}">{{ p.title }}</a>
        <div class="meta">{{ p.created_at or '' }} · {{ p.comments }} comments</div></div>
      {% if p.status %}<span class="badge {{ p.status }}">{{ p.status }}</span>{% endif %}
    </div>
    {% else %}<p class="empty">No posts yet.</p>{% endfor %}
  </div>
</div>

<div class="card">
  <h2>Subscribers ({{ subs | length }})</h2>
  {% for s in subs %}
  <div class="row">
    <div>{{ s.username }} <span class="meta">since {{ s.created_at or '?' }}</span></div>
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
<p class="meta"><a href="{{ url_for('channel', channel_id=item.channel_id) }}">← {{ item.channel_name }}</a></p>
<h1>{{ item.title }}</h1>
<p class="sub">
  {{ 'Video' if kind == 'video' else 'Post' }} · {{ item.created_at or '' }}
  {% if kind == 'post' and item.status %} · <span class="badge {{ item.status }}">{{ item.status }}</span>{% endif %}
</p>

<div class="card">
  {% if kind == 'video' %}
    <a href="{{ item.URL }}" target="_blank" rel="noopener">{{ item.URL }}</a>
  {% else %}
    <p style="margin:0">{{ item.body or 'No content.' }}</p>
  {% endif %}
</div>

<div class="card">
  <h2>Comments ({{ comments | length }})</h2>
  {% for c in comments %}
  <div class="comment">
    <b>{{ c.username }}</b> <span class="meta">{{ c.created_at or '' }}</span>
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
    <select name="role"><option>member</option><option>moderator</option><option>admin</option></select>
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
}

app.jinja_loader = DictLoader(TEMPLATES)


if __name__ == "__main__":
    app.run(debug=True)
