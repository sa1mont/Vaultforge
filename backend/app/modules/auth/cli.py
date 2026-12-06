"""Create a first administrator or explicitly bind an old player. Never prints passwords."""
import argparse
import asyncio
from getpass import getpass
from uuid import UUID

from pydantic import ValidationError

from app.db import models  # noqa: F401
from app.db.session import SessionLocal, engine
from app.modules.auth.schemas import Credentials
from app.modules.auth.service import AccountConflict, create_account, signing_secret


async def run(username, password, role, player_id):
    signing_secret()
    try:
        async with SessionLocal() as session:
            account = await create_account(session, username, password, player_id=player_id, role=role)
        print(f"Created {account.role} account {account.username}; player_id={account.player_id}")
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["create-admin", "create-player-account"])
    parser.add_argument("--username", required=True)
    parser.add_argument("--player-id", type=UUID, help="Explicitly bind an existing player; otherwise creates a fresh player")
    args = parser.parse_args()
    password = getpass("New password (12–128 characters): ")
    if password != getpass("Repeat password: "):
        parser.error("Passwords do not match")
    try:
        Credentials(username=args.username, password=password)
        asyncio.run(run(args.username, password, "admin" if args.command=="create-admin" else "player", args.player_id))
    except ValidationError:
        parser.error("Invalid username or password length")
    except AccountConflict as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
