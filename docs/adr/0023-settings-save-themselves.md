# adr-0023: settings save one field at a time, in order, with undo

status: accepted · date: 2026-12-24

## context
the profile was one form with a save button, and leaving the page dropped what had not been saved. the agreed design has no button: a field saves on a pause or when it is left, and can be undone. `PUT /profile` takes the whole profile, so saving on every field would send the other eleven with it, as they were when the page loaded.

that is how an edit gets lost: two tabs put each other's fields back; a slow request lands after a newer one; reading someone's links (up to two minutes) returned a copy of the form as it was when the button was pressed, over anything typed since.

## decision
`PATCH /profile` saves only what is sent. inside `rates` and `links` the database merges (`coalesce(x, '{}') || new`), so the hourly rate does not carry the currency with it. the workspace row is locked, as for other writes that may create a row.

in the browser (`lib/profile-save.ts`) each box keeps what it holds, what was last sent and what the server last answered with. saves go one at a time in the order made, from a queue that outlives the page. leaving the page saves what was still waiting for a pause. undo puts back the last confirmed value, and does nothing if the box has been typed over since. what is read from the links is merged into the boxes as they are when it arrives.

## rejected alternatives
- **keep `PUT` and send the whole form on every field:** no api change, and the two-tab and late-request cases stay.
- **a version number on the profile, refusing a stale write:** a conflict the person would have to resolve, for fields that have nothing to do with each other.
- **send saves in parallel and drop late answers:** dropping an answer does not drop the write. only order does.
- **finish saving with `keepalive` as the tab closes:** it covers one request, not one still in the queue behind another. the browser asks before closing while anything is unsaved, which is within about a second of typing.

## consequences
- a value the column cannot hold is refused by the api as well as by the page.
- a save that fails keeps what was typed, says so under the box and offers to try again.
- two tabs editing the same box: the last one to leave it wins.
- `PUT /profile` stays for setup, which writes a whole profile at once.
- `tests/integration/test_profile.py` covers the api. the browser side has no test runner; it was checked by hand with a delayed first request and by going back mid-edit.
