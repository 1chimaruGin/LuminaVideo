"""Give an account credits, by its email — for support, refunds by hand, and the team's own use.

Payments are not connected yet, so until they are this is how credits reach anyone beyond the
welcome grant. It writes one ordinary `grant` entry to the ledger, so the credits show in the
person's history like any other and the balance stays the ledger's sum.

    uv run python scripts/grant_credits.py you@example.com 5000
    uv run python scripts/grant_credits.py you@example.com 5000 --reason "support: failed export"
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import func, select

from lumina.db.base import sessionmaker_for
from lumina.db.models import User
from lumina.domain.money import Cents
from lumina.state.ledger import Ledger


async def main(email: str, amount: int, reason: str) -> int:
    if amount <= 0:
        print("the amount must be a positive number of credits", file=sys.stderr)
        return 2
    async with sessionmaker_for()() as session:
        user = await session.scalar(
            select(User).where(func.lower(User.email) == email.strip().lower())
        )
        if user is None:
            print(f"no account with the email {email}", file=sys.stderr)
            return 1
        ledger = Ledger(session)
        await ledger.grant(user.id, Cents(amount), reason=reason)
        await session.commit()
        available, _, _ = await ledger.balance(user.id)
        print(f"gave {amount} credits to {user.email}; balance now {int(available)}")
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email")
    parser.add_argument("amount", type=int, help="credits; one credit is one US cent")
    parser.add_argument("--reason", default="grant", help="shown in the person's history")
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.email, args.amount, args.reason)))
