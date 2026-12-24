# a settings page with no save button

## problem
the profile was one long form with a save button. move to another page and whatever had not been saved was gone, without a word. the new design drops the button: every box saves by itself, and each save can be undone.

"save on blur" sounds like an afternoon. the trouble is what "save" meant here.

## measurement
- the only write was `PUT /profile`, and it takes the whole profile: saving one box sends the other eleven with it, as they were when the page loaded.
- so two tabs put each other's fields back, and a slow request that lands late undoes a newer one.
- the page already had a third case. "read my work again" takes up to two minutes, and it merged what it found into a copy of the form made when the button was pressed. anything typed in between was overwritten.

## options
- keep `PUT` and send the form on every box.
- version the profile and refuse a stale write.
- save only the box that changed, one at a time, in order.

## decision
the last. `PATCH /profile` writes what it is sent, and for the two columns that hold objects it merges in the database, so the rate does not carry the currency along. in the page, saves go through one queue that outlives the screen, and each box remembers three things: what it holds, what was last sent, and what the server confirmed. undo goes back to the last confirmed value, and does nothing if the box has been typed over since. (`docs/adr/0023-settings-save-themselves.md`)

## result
- with the first save held back 2.5 s and a second made meanwhile, the second waited its turn and the newer value is what was stored.
- going back a page in the middle of typing saved it, with the "saved, undo" message following to the next screen.
- a bad value turns the box red, says why, and is not sent.
- eight tests for the save against a real postgres, two writes at once among them. the browser side has no test runner and was checked by hand.

## lesson
removing a save button moves its job into the code. the button was deciding what got sent, when, and in what order; without it, each of those has to be decided again.
