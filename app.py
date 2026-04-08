import os
import csv
import io

from flask import (
    Flask, render_template, request, redirect, url_for,
    session, jsonify, Response, flash,
)

import database
import gmail_client
from config import SECRET_KEY, CREDENTIALS_PATH

app = Flask(__name__)
app.secret_key = SECRET_KEY

database.init_db()


# ---------------------------------------------------------------------------
# Main views
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    if not gmail_client.is_authenticated():
        return redirect(url_for('auth_login'))

    search = request.args.get('search', '').strip()
    sort = request.args.get('sort', 'last_seen')
    page = max(1, int(request.args.get('page', 1)))

    contacts, total = database.get_contacts(search=search, sort=sort, page=page)
    stats = database.get_stats()
    sync_state = database.get_sync_state()
    total_pages = max(1, (total + 49) // 50)

    return render_template(
        'index.html',
        contacts=contacts,
        total=total,
        stats=stats,
        sync_state=sync_state,
        search=search,
        sort=sort,
        page=page,
        total_pages=total_pages,
    )


@app.route('/contact/<int:contact_id>')
def contact_detail(contact_id):
    contact = database.get_contact(contact_id)
    if not contact:
        flash('Contact not found.', 'error')
        return redirect(url_for('index'))
    return render_template('contact.html', contact=contact)


@app.route('/contact/<int:contact_id>/notes', methods=['POST'])
def update_notes(contact_id):
    database.update_contact_notes(contact_id, request.form.get('notes', ''))
    flash('Notes saved.', 'success')
    return redirect(url_for('contact_detail', contact_id=contact_id))


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------

@app.route('/sync')
def sync_page():
    return render_template(
        'sync.html',
        progress=gmail_client.get_sync_progress(),
        sync_state=database.get_sync_state(),
    )


@app.route('/sync/start', methods=['POST'])
def sync_start():
    if not gmail_client.is_authenticated():
        return jsonify({'error': 'Not authenticated'}), 401
    started = gmail_client.start_sync()
    return jsonify({
        'started': started,
        'message': 'Sync started.' if started else 'Sync is already running.',
    })


@app.route('/sync/status')
def sync_status():
    progress = gmail_client.get_sync_progress()
    return jsonify({**progress, 'stats': database.get_stats()})


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

@app.route('/auth/login')
def auth_login():
    if not os.path.exists(CREDENTIALS_PATH):
        return render_template('setup.html')
    auth_url, state = gmail_client.get_authorization_url()
    session['oauth_state'] = state
    return redirect(auth_url)


@app.route('/auth/callback')
def auth_callback():
    if 'error' in request.args:
        flash(f'Google authorisation denied: {request.args["error"]}', 'error')
        return redirect(url_for('auth_login'))
    code = request.args.get('code')
    if not code:
        flash('Authorisation failed — no code returned.', 'error')
        return redirect(url_for('auth_login'))
    try:
        gmail_client.exchange_code(code)
        flash('Gmail connected successfully!', 'success')
    except Exception as exc:
        flash(f'Authorisation error: {exc}', 'error')
    return redirect(url_for('index'))


@app.route('/auth/logout')
def auth_logout():
    from config import TOKEN_PATH
    if os.path.exists(TOKEN_PATH):
        os.remove(TOKEN_PATH)
    flash('Disconnected from Gmail.', 'success')
    return redirect(url_for('auth_login'))


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

@app.route('/export')
def export_contacts():
    contacts, _ = database.get_contacts(per_page=100_000)
    fields = ['name', 'email', 'first_seen', 'last_seen',
              'email_count', 'sent_count', 'received_count', 'notes']
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction='ignore')
    writer.writeheader()
    writer.writerows(contacts)
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=crm_contacts.csv'},
    )


if __name__ == '__main__':
    app.run(debug=True, port=5000)
