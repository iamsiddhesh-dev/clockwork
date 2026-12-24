# writing the privacy page found a leak

## problem
clockwork had no front door. a visitor got a sign-in form, and nothing said what the app does, what it reads or who sees it. it needed a front page, a privacy page and terms, and one rule for all three: say only what the code does.

## measurement
the privacy page was written from the code, one sentence at a time. this one did not hold: "what a client wrote goes only to models that don't train on it."
- replies read from gmail: true. messages from the public form: true.
- a reply the freelancer pastes into a conversation that began with a pitch: false. it could go to a free tier that may use it to improve its products. pasting is the main way in for answers that arrive on a job board.

the rule was written for gmail, because google's policy asks for it, and later stretched to the form. it named the two ways in it knew of. the third was older than both.

## options
- write the exception into the page.
- mark pasted replies as a third case.
- ask whether a client wrote it, not how it arrived.

## decision
the last. any message from the client's side now counts, and the check got shorter. (`docs/adr/0015-gmail-receive.md`, `docs/adr/0024-front-page.md`)

## result
- the page says it without an exception, and a test holds it.
- that test passed the first time, against the old code too. the test helper makes every conversation one from the form, which the old rule did cover. it now starts from a pitch, fails on the old rule and passes on the new.
- the demo's invented clients count as clients too, so it leans on one provider more. left that way: someone may paste a real reply into a demo.
- the front page is a static file, 5.6 ms from the server on a laptop against 14.4 ms for the sign-in page. largest paint 2.9 s on a throttled phone, about what the app's own pages take. (`docs/perf/pages.md`)

pressing the buttons found one more. going from the front page into the demo and back, an animation drew one last frame on a page that was already gone, and threw. it had never shown while only the front page was being looked at.

## lesson
a privacy page is a test you write in plain words. and a new test has to be seen failing on the old code, or it says nothing.
