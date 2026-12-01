
import time
import logging
from .database import get_db_connection

# Security for accounts

MAX_PASSWORD_ATTEMPTS = 5
PASSWORD_ATTEMPT_WINDOW = 15 * 60
PASSWORD_LOCKOUT_SECONDS = 15 * 60

# Limits based on IP

MAX_IP_ATTEMPTS = 15
IP_ATTEMPT_WINDOW = 15 * 60


# Initializes database tables for login security

def init_rate_limit_db():
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS password_attempts (
                user_id INTEGER NOT NULL,
                attempted_at REAL NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS password_lockouts (
                user_id INTEGER PRIMARY KEY,
                locked_until REAL NOT NULL,
                FOREIGN KEY (user_id)
                    REFERENCES users(id)
                    ON DELETE CASCADE
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS ip_attempts (
                ip_address TEXT NOT NULL,
                attempted_at REAL NOT NULL
            )
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_password_attempts
            ON password_attempts (user_id, attempted_at)
        """)

        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_ip_attempts
            ON ip_attempts (ip_address, attempted_at)
        """)

        conn.commit()

    finally:
        conn.close()
