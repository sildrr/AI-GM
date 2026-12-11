"""Local password accounts and persistent identities; no plaintext passwords."""
import hashlib
import hmac
import secrets
import sqlite3
import time
from fastapi import HTTPException
from .store import uid


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1, dklen=32).hex()
    return salt + ':' + digest


def check_password(password, stored):
    salt, _ = stored.split(':', 1)
    return hmac.compare_digest(password_hash(password, salt), stored)


class Accounts:
    def __init__(self, store):
        self.store = store
        self.attempts = {}
        self.dummy_hash = password_hash('unavailable-account')
        with store.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS accounts (
              member TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL,
              display_name TEXT NOT NULL, password_hash TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS authenticated_sessions (
              token TEXT PRIMARY KEY, member TEXT NOT NULL, expires REAL NOT NULL);
            ''')

    def info(self, member):
        with self.store.lock, self.store.connect() as db:
            row = db.execute('SELECT member, username, display_name FROM accounts WHERE member=?', (member,)).fetchone()
            return dict(zip(('id', 'username', 'display_name'), row)) if row else None

    def session(self, token):
        if not token:
            return None
        with self.store.lock, self.store.connect() as db:
            row = db.execute('SELECT member FROM authenticated_sessions WHERE token=? AND expires>?',
                             (hashlib.sha256(token.encode()).hexdigest(), time.time())).fetchone()
            return row[0] if row else None

    def issue(self, member, old_token=None):
        token = secrets.token_urlsafe(32)
        with self.store.lock, self.store.connect() as db:
            if old_token:
                db.execute('DELETE FROM authenticated_sessions WHERE token=?', (hashlib.sha256(old_token.encode()).hexdigest(),))
            db.execute('INSERT INTO authenticated_sessions VALUES (?,?,?)',
                       (hashlib.sha256(token.encode()).hexdigest(), member, time.time() + 30 * 86400))
        return token

    def logout(self, token):
        if token:
            with self.store.lock, self.store.connect() as db:
                db.execute('DELETE FROM authenticated_sessions WHERE token=?', (hashlib.sha256(token.encode()).hexdigest(),))

    def throttle(self, address):
        current = time.monotonic()
        with self.store.lock:
            self.attempts = {k:v for k,v in self.attempts.items() if current-v[0] < 300}
            start, count = self.attempts.get(address, (current, 0))
            if count >= 15:
                raise HTTPException(429, '登录或注册尝试过于频繁，请5分钟后重试。')
            self.attempts[address] = (start, count + 1)

    def register(self, username, password, display_name, legacy_member=None):
        hashed = password_hash(password)
        with self.store.lock, self.store.connect() as db:
            member = legacy_member or uid()
            if db.execute('SELECT 1 FROM accounts WHERE member=?', (member,)).fetchone():
                member = uid()
            try:
                db.execute('INSERT INTO accounts VALUES (?,?,?,?)',
                           (member, username.lower(), display_name or username, hashed))
            except sqlite3.IntegrityError:
                raise HTTPException(409, '用户名已存在。') from None
            # The former owner can only be adopted through its existing browser session.
            # A genuinely fresh installation assigns ownership to the first registered account.
            db.execute("INSERT OR IGNORE INTO metadata VALUES ('owner',?)", (member,))
        # Legacy single-user saves often assigned all AI companions to the browser.
        # Keep one personal PC and turn the rest into unassigned AI companions.
        for snapshot in self.store.all('rooms'):
            owned = [c for c in snapshot['characters'] if c['owner'] == member]
            if len(owned) > 1:
                keep = next((c['id'] for c in owned if c['mode'] == 'human'), owned[0]['id'])
                with self.store.edit(snapshot['id']) as room:
                    for c in room['characters']:
                        if c['owner'] == member and c['id'] != keep:
                            c['owner'], c['mode'] = None, 'ai'
                            c['control_version'] += 1
        return member

    def login(self, username, password):
        with self.store.lock, self.store.connect() as db:
            row = db.execute('SELECT member, password_hash FROM accounts WHERE username=?', (username.lower(),)).fetchone()
        # Use the same expensive check for unknown names to avoid a fast username oracle.
        stored = row[1] if row else self.dummy_hash
        valid = check_password(password, stored)
        if not row or not valid:
            raise HTTPException(401, '用户名或密码错误。')
        return row[0]
