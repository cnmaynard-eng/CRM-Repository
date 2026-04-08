import sqlite3
import json
from datetime import datetime
from config import DATABASE_PATH


def get_db():
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE NOT NULL,
                name TEXT,
                first_seen TEXT,
                last_seen TEXT,
                email_count INTEGER DEFAULT 0,
                sent_count INTEGER DEFAULT 0,
                received_count INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                tags TEXT DEFAULT '[]',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS interactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                contact_id INTEGER NOT NULL,
                date TEXT,
                subject TEXT,
                direction TEXT,
                thread_id TEXT,
                message_id TEXT UNIQUE,
                FOREIGN KEY (contact_id) REFERENCES contacts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sync_state (
                id INTEGER PRIMARY KEY DEFAULT 1,
                status TEXT DEFAULT 'idle',
                progress INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0,
                message TEXT DEFAULT '',
                error TEXT DEFAULT '',
                started_at TEXT,
                completed_at TEXT
            );

            INSERT OR IGNORE INTO sync_state (id) VALUES (1);

            CREATE INDEX IF NOT EXISTS idx_contacts_email ON contacts(email);
            CREATE INDEX IF NOT EXISTS idx_contacts_last_seen ON contacts(last_seen DESC);
            CREATE INDEX IF NOT EXISTS idx_contacts_email_count ON contacts(email_count DESC);
            CREATE INDEX IF NOT EXISTS idx_interactions_contact_id ON interactions(contact_id);
            CREATE INDEX IF NOT EXISTS idx_interactions_date ON interactions(date DESC);
        ''')


def upsert_contact(email, name=None, date=None, direction='received',
                   subject=None, message_id=None, thread_id=None):
    """Insert or update a contact, and log the interaction if message_id is given."""
    with get_db() as conn:
        existing = conn.execute(
            'SELECT id, name, first_seen, last_seen, email_count, sent_count, received_count '
            'FROM contacts WHERE email = ?', (email,)
        ).fetchone()

        if existing:
            contact_id = existing['id']
            # Keep better name: prefer provided name if current is missing or is just the email
            update_name = (
                name if (name and name != email and (not existing['name'] or existing['name'] == email))
                else existing['name']
            )
            first_seen = (
                min(existing['first_seen'], date)
                if existing['first_seen'] and date else existing['first_seen'] or date
            )
            last_seen = (
                max(existing['last_seen'], date)
                if existing['last_seen'] and date else existing['last_seen'] or date
            )
            conn.execute(
                '''UPDATE contacts
                   SET name=?, first_seen=?, last_seen=?,
                       email_count=email_count+1,
                       sent_count=sent_count+?,
                       received_count=received_count+?,
                       updated_at=CURRENT_TIMESTAMP
                   WHERE id=?''',
                (update_name, first_seen, last_seen,
                 1 if direction == 'sent' else 0,
                 1 if direction == 'received' else 0,
                 contact_id)
            )
        else:
            conn.execute(
                '''INSERT INTO contacts
                   (email, name, first_seen, last_seen, email_count, sent_count, received_count)
                   VALUES (?, ?, ?, ?, 1, ?, ?)''',
                (email, name or email, date, date,
                 1 if direction == 'sent' else 0,
                 1 if direction == 'received' else 0)
            )
            contact_id = conn.execute(
                'SELECT id FROM contacts WHERE email = ?', (email,)
            ).fetchone()['id']

        if message_id:
            conn.execute(
                '''INSERT OR IGNORE INTO interactions
                   (contact_id, date, subject, direction, thread_id, message_id)
                   VALUES (?, ?, ?, ?, ?, ?)''',
                (contact_id, date, subject, direction, thread_id, message_id)
            )

        return contact_id


def get_contacts(search=None, sort='last_seen', page=1, per_page=50):
    with get_db() as conn:
        where = ''
        params = []
        if search:
            where = 'WHERE (email LIKE ? OR name LIKE ?)'
            params = [f'%{search}%', f'%{search}%']

        order_map = {
            'last_seen': 'last_seen DESC',
            'first_seen': 'first_seen ASC',
            'email_count': 'email_count DESC',
            'name': 'LOWER(name) ASC',
        }
        order = order_map.get(sort, 'last_seen DESC')
        offset = (page - 1) * per_page

        total = conn.execute(
            f'SELECT COUNT(*) FROM contacts {where}', params
        ).fetchone()[0]

        rows = conn.execute(
            f'SELECT * FROM contacts {where} ORDER BY {order} LIMIT ? OFFSET ?',
            params + [per_page, offset]
        ).fetchall()

        return [dict(r) for r in rows], total


def get_contact(contact_id):
    with get_db() as conn:
        row = conn.execute('SELECT * FROM contacts WHERE id = ?', (contact_id,)).fetchone()
        if not row:
            return None
        contact = dict(row)
        interactions = conn.execute(
            'SELECT * FROM interactions WHERE contact_id = ? ORDER BY date DESC LIMIT 200',
            (contact_id,)
        ).fetchall()
        contact['interactions'] = [dict(i) for i in interactions]
        return contact


def update_contact_notes(contact_id, notes):
    with get_db() as conn:
        conn.execute(
            'UPDATE contacts SET notes=?, updated_at=CURRENT_TIMESTAMP WHERE id=?',
            (notes, contact_id)
        )


def update_sync_state(**kwargs):
    with get_db() as conn:
        fields = ', '.join(f'{k}=?' for k in kwargs)
        conn.execute(
            f'UPDATE sync_state SET {fields} WHERE id=1', list(kwargs.values())
        )


def get_sync_state():
    with get_db() as conn:
        row = conn.execute('SELECT * FROM sync_state WHERE id=1').fetchone()
        return dict(row) if row else {}


def get_stats():
    with get_db() as conn:
        total_contacts = conn.execute('SELECT COUNT(*) FROM contacts').fetchone()[0]
        total_interactions = conn.execute('SELECT COUNT(*) FROM interactions').fetchone()[0]
        active_contacts = conn.execute(
            "SELECT COUNT(*) FROM contacts WHERE last_seen >= date('now', '-1 year')"
        ).fetchone()[0]
        return {
            'total_contacts': total_contacts,
            'total_interactions': total_interactions,
            'active_contacts': active_contacts,
        }
