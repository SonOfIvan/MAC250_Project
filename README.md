# MAC 250 Project — YouTube Clone (Team 2)

![YouTube Clone](https://img.shields.io/badge/YouTube_Clone-Team_2-FF0000?style=for-the-badge&logo=youtube&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.x-3776AB?style=flat-square&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-Web_App-000000?style=flat-square&logo=flask&logoColor=white)
![MySQL](https://img.shields.io/badge/MySQL-3NF_Database-4479A1?style=flat-square&logo=mysql&logoColor=white)

A relational database and full-stack web application modeling core YouTube functionality—including users, creator channels, subscriptions, videos, community posts, and nested comment threads—built for **MAC 250 (Database Systems)**.

## Team 2 Contributors
* **Joel Hendriks**
* **Juan Lituma**
* **Jennifer Peterson**
* **Luka Ivanov**
* **Susan Munywoki**

---

## Tech Stack
* **Database:** MySQL (3NF Relational Schema)
* **Backend / Frontend:** Python 3, Flask, Jinja2, HTML/CSS
* **Database Driver:** `mysql-connector-python`

---

## Repository Structure

| File | Description |
| :--- | :--- |
| `Team 2 - Week 3 group exercise .txt` | Initial DBML schema design, sample records, and analytical query drafts. |
| `Team 2.sql` | Early DDL/DML SQL export from the DBML schema. |
| `gApp.sql` | Production MySQL schema (`youtube` database) with pluralized tables, video duration/view tracking, and foreign key constraints. |
| `gSeed.sql` | Sample dataset populating 100 users, 100 channels, 100 videos, 100 posts, 100 subscriptions, and 200 comments. |
| `gApp.py` | Flask web application providing the UI and CRUD routes for channels, videos, posts, subscriptions, and users. |
| `queries.sql` | Core analytical SQL queries (total views per channel, average video duration per creator, monthly upload counts). |
| `sumOfViewCount.sql` | Standalone query aggregating total view counts across channels. |

---

## Database Schema Overview

The `youtube` database consists of **7 normalized tables**:
* **`users`**: Stores `user_id` (PK), `username`, `role` (`admin`, `moderator`, `member`), and `created_at`.
* **`channels`**: Stores `channel_id` (PK), `user_id` (FK → `users`), `channel_name`, and `description`.
* **`subscribed`**: Junction table tracking user-to-channel subscriptions (`user_id` FK, `channel_id` FK, `created_at`).
* **`videos`**: Stores `video_id` (PK), `channel_id` (FK → `channels`), `title`, `URL`, `duration` (in seconds), `view_count`, and `created_at`.
* **`posts`**: Stores community posts (`post_id` PK, `channel_id` FK, `title`, `body`, `status` [`published`, `draft`, `archived`], `created_at`).
* **`video_comment`**: Stores comments on videos (`video_comment_id` PK, `user_id` FK, `video_id` FK, `title`, `body`, `created_at`).
* **`post_comment`**: Stores comments on posts (`post_comment_id` PK, `user_id` FK, `post_id` FK, `title`, `body`, `created_at`).

---

## Setup & Installation

### 1. Set Up the MySQL Database
1. Ensure your MySQL server is running locally.
2. Open MySQL Workbench (or the MySQL CLI) and run **`gApp.sql`** to create the `youtube` database and tables.
3. Run **`gSeed.sql`** to populate the database with sample users, channels, videos, posts, and comments.

### 2. Configure Database Credentials
Open **`gApp.py`** and update `DB_CONFIG` with your local MySQL root password:
```python
DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 3306,
    "user": "root",
    "password": "YOUR_ROOT_PASSWORD",
    "database": "youtube",
}
