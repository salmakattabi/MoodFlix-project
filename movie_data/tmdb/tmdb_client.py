"""TMDB API client, local credentials, and atomic cache helpers."""
import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def valid_id(value):
    """Reject null, blank, boolean, zero, and malformed TMDB identifiers."""
    return bool(re.fullmatch(r'[1-9][0-9]*', str(value)))


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(path)


class Client:
    def __init__(self, token, requests_per_second=15):
        self.token = token
        self.delay = 1 / requests_per_second
        self.lock = threading.Lock()
        self.next_request = 0.0
        # Use the system trust store on macOS; never disable TLS verification.
        self.context = ssl.create_default_context()
        if Path('/etc/ssl/cert.pem').is_file():
            self.context.load_verify_locations('/etc/ssl/cert.pem')

    # Share one rate limit across export workers.
    def wait_for_request_slot(self):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_request)
            self.next_request = slot + self.delay
        time.sleep(slot - now)

    def get(self, endpoint, **params):
        url = 'https://api.themoviedb.org/3/' + endpoint
        if params:
            url += '?' + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={
            'Authorization': 'Bearer ' + self.token,
            'Accept': 'application/json',
            'User-Agent': 'WeatherMoodMovieProject/1.0',
        })
        for attempt in range(6):
            self.wait_for_request_slot()
            try:
                with urllib.request.urlopen(request, context=self.context, timeout=45) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                if error.code == 404:
                    return None
                if error.code not in (429, 500, 502, 503, 504):
                    raise RuntimeError(f'TMDB returned HTTP {error.code} for {endpoint}') from None
                retry = error.headers.get('Retry-After', '')
                time.sleep(float(retry) if retry.isdigit() else min(2 ** attempt, 30))
            # Retry transient disconnects as well as URL and timeout errors.
            except (urllib.error.URLError, TimeoutError, ConnectionError,
                    http.client.IncompleteRead,
                    ssl.SSLEOFError):
                time.sleep(min(2 ** attempt, 30))
        raise RuntimeError(f'TMDB request failed after retries: {endpoint}')


def load_token():
    token = os.environ.get('TMDB_READ_ACCESS_TOKEN')
    if not token and (ROOT / '.env').is_file():
        for line in (ROOT / '.env').read_text().splitlines():
            if line.startswith('TMDB_READ_ACCESS_TOKEN='):
                token = line.split('=', 1)[1].strip().strip('\"\'')
    if not token:
        raise RuntimeError('Set TMDB_READ_ACCESS_TOKEN in the environment or movie_data/tmdb/.env')
    return token

