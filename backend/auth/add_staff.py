# Add a staff account to users.db.
# Run from the repo root:  python -m backend.auth.add_staff
# The password is typed with hidden input and is never printed or saved in plain text.

from getpass import getpass

from backend.auth.database import create_staff_user
from backend.auth.seed_users import create_users_table


def main():
    # Make sure the users table exists on a fresh setup
    create_users_table()

    username = input("New staff username: ").strip()
    password = getpass("Starting password: ")
    confirm = getpass("Confirm password: ")

    if password != confirm:
        print("Passwords did not match. No account was created.")
        return

    result = create_staff_user(username, password)

    if result == "created":
        print(f"Staff account '{username}' created. They will set up 2FA on first login.")
    elif result == "exists":
        print(f"Username '{username}' already exists. The existing account was not changed.")
    else:
        print("Username and password are both required. No account was created.")


if __name__ == "__main__":
    main()
