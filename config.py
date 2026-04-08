import os
import datetime

# Gmail API OAuth scopes — read-only access to email metadata
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

# File paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE_PATH = os.path.join(BASE_DIR, 'crm.db')
TOKEN_PATH = os.path.join(BASE_DIR, 'token.json')
CREDENTIALS_PATH = os.path.join(BASE_DIR, 'credentials.json')

# Flask secret key — override in production via environment variable
SECRET_KEY = os.environ.get('FLASK_SECRET_KEY', 'change-this-in-production')

# OAuth redirect URI — must match what's set in Google Cloud Console
REDIRECT_URI = os.environ.get('REDIRECT_URI', 'http://localhost:5000/auth/callback')

# Sync start date: 10 years ago
_ten_years_ago = datetime.datetime.now() - datetime.timedelta(days=365 * 10)
SYNC_START_DATE = _ten_years_ago.strftime('%Y/%m/%d')
