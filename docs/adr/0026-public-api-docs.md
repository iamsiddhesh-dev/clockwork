# adr-0026: the api's own documentation stays public

status: accepted · date: 2026-12-24

## context
fastapi serves `/docs` and `/openapi.json` to anyone, on live too. they list every route, including the ones only the scheduler and the owner may call. nobody had decided that they should be open.

## decision
leave them on. the repository is public, so the list tells a reader nothing the code does not. every route that touches a workspace asks for a token, the scheduler's asks for its secret, and the owner's checks who is asking. the public ones have limits of their own.

## rejected alternatives
- **turn them off on live:** hides from visitors what the repository shows, and is easy to mistake for protection.
- **show them to the owner only:** a sign-in for a page with nothing private on it.

## consequences
- a route's name and its docstring are public the day it is deployed.
- a route is safe because of what it checks, never because nobody knows of it. `test_tenancy.py` goes through them with another workspace's token.
- if the repository is ever closed, decide this again.
