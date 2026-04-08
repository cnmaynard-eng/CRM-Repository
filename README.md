# Gmail CRM

A lightweight CRM that pulls all your contacts from Gmail (last 10 years) and lets you browse, search, and annotate them in a clean web UI.

## Features

- **Gmail sync** — fetches email metadata from the last 10 years using the Gmail API
- **Contact extraction** — parses From / To / CC headers to build contact profiles
- **Interaction history** — tracks every email per contact with sent/received counts
- **Search & sort** — filter by name or email; sort by recency, frequency, or name
- **Notes** — add free-text notes to any contact
- **CSV export** — download all contacts as a spreadsheet
- **Privacy-first** — only email metadata is read; body content is never accessed

## Quick start

### 1. Install dependencies

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Set up Google OAuth credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com) and create a project.
2. Enable the **Gmail API** (APIs & Services → Library).
3. Configure the **OAuth consent screen** (External; add your Gmail as a test user).
4. Create **OAuth 2.0 credentials** (Web application).
   - Authorised redirect URI: `http://localhost:5000/auth/callback`
5. Download the JSON and save it as **`credentials.json`** in this directory.

### 3. Run the app

```bash
python app.py
```

Open [http://localhost:5000](http://localhost:5000), connect your Gmail account, then click **Sync Gmail**.

## File overview

| File | Purpose |
|---|---|
| `app.py` | Flask web application & routes |
| `gmail_client.py` | Gmail API OAuth + contact extraction + background sync |
| `database.py` | SQLite schema, CRUD helpers |
| `config.py` | Paths, scopes, sync start date |
| `templates/` | Jinja2 HTML templates (Bootstrap 5) |
| `static/style.css` | Custom styles |

## Security notes

- `credentials.json` and `token.json` are git-ignored — never commit them.
- The Flask secret key should be overridden in production via `FLASK_SECRET_KEY` env var.
- The OAuth scope is `gmail.readonly` — no write access is requested.
