import os
import email.utils
import threading
import time
from datetime import datetime

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

import database
from config import SCOPES, TOKEN_PATH, CREDENTIALS_PATH, REDIRECT_URI, SYNC_START_DATE

# Automated sender patterns to skip (transactional / system email)
_SKIP_PATTERNS = [
    'noreply', 'no-reply', 'donotreply', 'do-not-reply',
    'mailer-daemon', 'postmaster', 'bounces@',
]

# Global in-memory sync progress (complements the DB state for live polling)
_sync_lock = threading.Lock()
_sync_progress = {
    'running': False,
    'processed': 0,
    'total': 0,
    'status': 'idle',
    'message': '',
    'error': '',
}


# ---------------------------------------------------------------------------
# OAuth helpers
# ---------------------------------------------------------------------------

def _get_flow():
    return Flow.from_client_secrets_file(
        CREDENTIALS_PATH, scopes=SCOPES, redirect_uri=REDIRECT_URI
    )


def get_authorization_url():
    flow = _get_flow()
    auth_url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true',
        prompt='consent',
    )
    return auth_url, state


def exchange_code(code):
    flow = _get_flow()
    flow.fetch_token(code=code)
    _save_token(flow.credentials)
    return flow.credentials


def _save_token(creds):
    with open(TOKEN_PATH, 'w') as fh:
        fh.write(creds.to_json())


def load_credentials():
    if not os.path.exists(TOKEN_PATH):
        return None
    creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            _save_token(creds)
        except Exception:
            return None
    return creds if (creds and creds.valid) else None


def is_authenticated():
    return load_credentials() is not None


def get_service():
    creds = load_credentials()
    return build('gmail', 'v1', credentials=creds) if creds else None


# ---------------------------------------------------------------------------
# Contact extraction helpers
# ---------------------------------------------------------------------------

def _should_skip(addr):
    low = addr.lower()
    return any(p in low for p in _SKIP_PATTERNS)


def _parse_addresses(header_value):
    """Return list of (name, email) from an RFC 2822 address header."""
    if not header_value:
        return []
    results = []
    for name, addr in email.utils.getaddresses([header_value]):
        addr = addr.lower().strip()
        if addr and '@' in addr and not _should_skip(addr):
            results.append((name.strip() or None, addr))
    return results


def _get_user_email(service):
    return service.users().getProfile(userId='me').execute().get('emailAddress', '').lower()


def _extract_contacts(msg, user_email):
    """Extract contacts to upsert from a Gmail message metadata resource."""
    headers = {
        h['name'].lower(): h['value']
        for h in msg.get('payload', {}).get('headers', [])
    }

    # Parse date
    msg_date = None
    date_str = headers.get('date', '')
    if date_str:
        try:
            msg_date = email.utils.parsedate_to_datetime(date_str).strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            pass
    if not msg_date:
        internal = msg.get('internalDate')
        if internal:
            msg_date = datetime.fromtimestamp(int(internal) / 1000).strftime('%Y-%m-%d %H:%M:%S')

    subject = (headers.get('subject') or '(no subject)')[:500]
    message_id = msg.get('id')
    thread_id = msg.get('threadId')

    from_addrs = _parse_addresses(headers.get('from', ''))
    user_is_sender = any(addr == user_email for _, addr in from_addrs)

    contacts = []
    if user_is_sender:
        # Outbound email — collect recipients
        for field in ('to', 'cc'):
            for name, addr in _parse_addresses(headers.get(field, '')):
                if addr != user_email:
                    contacts.append(dict(
                        email=addr, name=name, direction='sent',
                        date=msg_date, subject=subject,
                        message_id=message_id, thread_id=thread_id,
                    ))
    else:
        # Inbound email — collect sender
        for name, addr in from_addrs:
            if addr != user_email:
                contacts.append(dict(
                    email=addr, name=name, direction='received',
                    date=msg_date, subject=subject,
                    message_id=message_id, thread_id=thread_id,
                ))
    return contacts


# ---------------------------------------------------------------------------
# Background sync
# ---------------------------------------------------------------------------

def _update_progress(**kwargs):
    with _sync_lock:
        _sync_progress.update(kwargs)
    database.update_sync_state(**{k: v for k, v in kwargs.items() if k != 'running'})


def _run_sync():
    _update_progress(
        running=True, processed=0, total=0,
        status='running', message='Initialising…', error='',
        started_at=datetime.now().isoformat(),
    )

    try:
        service = get_service()
        if not service:
            raise RuntimeError('Not authenticated with Gmail')

        user_email = _get_user_email(service)
        _update_progress(message=f'Listing emails since {SYNC_START_DATE}…')

        # ---- Collect all message IDs ----
        query = f'after:{SYNC_START_DATE} -in:draft -in:spam'
        message_ids = []
        page_token = None

        while True:
            kwargs = {'userId': 'me', 'q': query, 'maxResults': 500}
            if page_token:
                kwargs['pageToken'] = page_token
            result = service.users().messages().list(**kwargs).execute()
            message_ids.extend(result.get('messages', []))
            page_token = result.get('nextPageToken')
            if not page_token:
                break
            _update_progress(message=f'Found {len(message_ids)} emails so far…')

        total = len(message_ids)
        _update_progress(total=total, message=f'Processing {total} emails…')

        # ---- Fetch metadata in batches of 50 using the batch API ----
        BATCH_SIZE = 50
        processed = 0

        for batch_start in range(0, total, BATCH_SIZE):
            batch_ids = message_ids[batch_start: batch_start + BATCH_SIZE]
            batch_results = []

            def _make_callback(out):
                def cb(request_id, response, exception):
                    if exception is None and response:
                        out.append(response)
                return cb

            batch = service.new_batch_http_request(callback=_make_callback(batch_results))
            for msg_ref in batch_ids:
                batch.add(service.users().messages().get(
                    userId='me',
                    id=msg_ref['id'],
                    format='metadata',
                    metadataHeaders=['From', 'To', 'Cc', 'Date', 'Subject'],
                ))

            try:
                batch.execute()
            except HttpError as exc:
                if exc.resp.status == 429:
                    time.sleep(5)
                # Continue — partial batch is still useful
            except Exception:
                pass

            for msg in batch_results:
                for c in _extract_contacts(msg, user_email):
                    try:
                        database.upsert_contact(**c)
                    except Exception:
                        pass

            processed += len(batch_ids)
            _update_progress(
                processed=processed,
                progress=processed,
                message=f'Processed {processed} of {total} emails…',
            )

            time.sleep(0.05)  # gentle rate-limit backoff

        _update_progress(
            running=False,
            status='complete',
            message=f'Sync complete — processed {total} emails.',
            completed_at=datetime.now().isoformat(),
        )

    except Exception as exc:
        msg = str(exc)
        _update_progress(
            running=False,
            status='error',
            error=msg,
            message=f'Error: {msg}',
            completed_at=datetime.now().isoformat(),
        )


def start_sync():
    """Launch sync in a background daemon thread. Returns False if already running."""
    with _sync_lock:
        if _sync_progress['running']:
            return False
    threading.Thread(target=_run_sync, daemon=True).start()
    return True


def get_sync_progress():
    with _sync_lock:
        return dict(_sync_progress)
