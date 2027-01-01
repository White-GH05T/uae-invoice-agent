"""Who is using the app.

Real use: REVIEWERS="Aisha:clerk:<token>,Omar:manager:<token>". Each person sends their own token, so every decision
carries a name that was proven, not typed. Demo: no tokens, anyone can act as the invented staff.
"""

from __future__ import annotations

import hmac

from .approvals import Reviewer

MIN_TOKEN = 24


def parse_reviewers(text: str) -> dict[str, Reviewer]:
    """Tokens and the people they belong to."""
    people: dict[str, Reviewer] = {}
    for entry in filter(None, (e.strip() for e in text.split(","))):
        parts = entry.split(":", 2)
        if len(parts) != 3 or parts[1] not in ("clerk", "manager") or not parts[0]:
            raise ValueError("REVIEWERS must look like Name:clerk:token,Name:manager:token")
        name, role, token = parts
        if len(token) < MIN_TOKEN:
            raise ValueError(f"The token for {name} is too short. Use at least {MIN_TOKEN} random characters.")
        if token in people or name in {p.name for p in people.values()}:
            raise ValueError("Every reviewer needs their own name and token.")
        people[token] = Reviewer(name, role)
    return people


def find_reviewer(people: dict[str, Reviewer], authorization: str | None) -> Reviewer | None:
    scheme, _, given = (authorization or "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    found = None
    for token, person in people.items():  # compare with all of them, in constant time
        if hmac.compare_digest(token.encode(), given.strip().encode()):
            found = person
    return found
