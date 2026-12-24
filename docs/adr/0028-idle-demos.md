# adr-0028: a demo nobody opens for 30 days is deleted

status: accepted · date: 2026-12-24

## context
anyone can start the demo, and each start makes a sign-in and a workspace of sample rows that stayed for good. the database is free tier, 500 mb, and a forgotten demo's check-ins still come due and ask the free models.

## decision
the worker's upkeep deletes demo workspaces not opened for 30 days, with their rows and sign-ins, 20 at a time. a sign-in that has an email is left alone whatever the workspace says. a delete that fails is logged and does not stop the drain.

## rejected alternatives
- **pg_cron running the delete:** lives only on the hosted database, so nothing would test it.
- **a button or a script:** someone has to remember it.
- **counting from when it was made:** would take a demo someone is still using.
- **7 days:** frees space sooner, and takes the demo of someone who comes back after a week. the space is not short yet.

## consequences
- a visitor back after 30 days is signed out and starts again.
- the privacy page and settings say 30 days, and change with the number.
- a sign-in that never got a workspace is not found by this and stays.
