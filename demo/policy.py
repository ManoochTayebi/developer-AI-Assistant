from fastapi import Header, HTTPException
from typing import Annotated

IDENTITIES = {"alice": {"orders": "developer"}, "bob": {"orders": "developer"},
              "eva": {"finance": "developer"}, "ruth": {"orders": "reviewer", "finance": "reviewer"}}


def identity(x_identity: Annotated[str, Header()], x_team: Annotated[str, Header()]):
    role = IDENTITIES.get(x_identity, {}).get(x_team)
    if not role:
        raise HTTPException(403, "Unknown identity or team membership")
    return x_identity, x_team, role
