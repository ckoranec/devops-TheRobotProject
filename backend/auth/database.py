
import os
import sqlite3

# Locate users.db in the same directory as this script.
DB_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "users.db"
)

def get_db_connection():
    # Open a database connection with foreign key enforcement
    conn = sqlite3.connect(DB_FILE)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def get_user_by_username(username):
    """Retrieve a user from the database by username."""

    conn = get_db_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (username,)
        )

        user = cursor.fetchone()
        return user

    finally:
        conn.close()

def get_user_by_id(user_id):
    """Retrieve a user from the database by id."""

    conn = sqlite3.connect(DB_FILE)

    try:
        cursor = conn.cursor()

        cursor.execute(
            "SELECT id, username, password_hash FROM users WHERE id = ?",
            (user_id,)
        )

        user = cursor.fetchone()
        return user

    finally:
        conn.close()

def update_user_password(username, new_password_hash):
    # Update a user's stored password hash

    conn = get_db_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (new_password_hash, username)
        )

        updated_rows = cursor.rowcount
        conn.commit()

        return updated_rows == 1

    finally:
        conn.close()

def create_staff_user(username, password):
    """Add a staff account with a hashed password.

    Returns "created", "exists" (username already taken; the existing
    account is left unchanged), or "invalid" (blank username or password).
    """
    from .password_hashing import hash_password

    username = (username or "").strip()
    if not username or not password:
        return "invalid"

    conn = get_db_connection()

    try:
        conn.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            (username, hash_password(password))
        )
        conn.commit()
        return "created"

    except sqlite3.IntegrityError:
        # UNIQUE(username) refused the insert; nothing was changed
        return "exists"

    finally:
        conn.close()

def create_staff_campus_mapping():
    # Create a table connecting campus IDs to staff user IDs
    conn = get_db_connection()

    try:

        conn.execute("""
            CREATE TABLE IF NOT EXISTS staff_campus_mapping (
                campus_id TEXT PRIMARY KEY,
                staff_user_id INTEGER UNIQUE NOT NULL,

                FOREIGN KEY (campus_id)
                    REFERENCES campus_accounts(campus_id),

                FOREIGN KEY (staff_user_id)
                    REFERENCES users(id)
            )
        """)

        conn.commit()

    finally:
        conn.close()

def get_staff_id_by_campus_id(campus_id):
    # Find the staff account linked to a campus ID
    conn = get_db_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT staff_user_id
            FROM staff_campus_mapping
            WHERE campus_id = ?
            """,
            (campus_id,)
        )

        result = cursor.fetchone()

        if result is None:
            return None

        return result[0]

    finally:
        conn.close()

if __name__ == "__main__":
    conn = get_db_connection()

    try:
        result = conn.execute("PRAGMA foreign_keys").fetchone()
        print("Foreign key enforcement:", result[0])
    finally:
        conn.close()
