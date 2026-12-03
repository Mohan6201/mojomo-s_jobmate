import argparse
import getpass

from .auth_routes import create_setup_token, owner_lock
from .db import connect, migrate
from .identity import normalize_email, password_hash


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate")
    enroll = commands.add_parser("enroll")
    enroll.add_argument("email")
    commands.add_parser("setup-token").add_argument("email")
    args = parser.parse_args()
    if args.command == "migrate":
        migrate()
        return

    try:
        email = normalize_email(args.email)
    except ValueError as exc:
        parser.error(str(exc))
    if args.command == "setup-token":
        try:
            with connect() as db:
                token = create_setup_token(db, email)
        except ValueError as exc:
            parser.error(str(exc))
        print("One-time setup code (expires in 15 minutes):")
        print(token)
        return
    password = getpass.getpass("Owner password (12 to 256 characters): ")
    if not 12 <= len(password) <= 256:
        parser.error("Password length must be 12 to 256 characters")
    if password != getpass.getpass("Confirm password: "):
        parser.error("The confirmation did not match. The account was not created")
    with connect() as db:
        owner_lock(db)
        result = db.execute(
            "INSERT INTO owner (email, password_hash) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (email, password_hash(password)),
        )
        if result.rowcount != 1:
            parser.error("An owner is already enrolled")
        db.execute("DELETE FROM owner_setup WHERE id = 1")
    print("Owner enrolled")


if __name__ == "__main__":
    main()
