# a real sign-in that keeps the thirty-second demo

## problem
a workspace was opened by its id, sent in a header, or by the email it was set up with. no password, no expiry, no check that the email was yours. the product's pitch is that it is already working thirty seconds in, so the fix could not put an email round trip in front of a first look.

## measurement
first, a test that signs in as workspace b and calls every route against workspace a's rows: the ones that name a row must answer 404 and change nothing, and the lists must not mention a. it reads the route table from the app and fails on a route nobody classified, so a new route cannot skip it. against the old code it found no leak, but four routes (pitch, quote, invoice, chase) answered 400 for another workspace's row, because the tools raised the same error for "not yours" as for "not allowed". they now raise `NotFound`, and the routes answer 404.

then the cost of checking a token: 0.17 ms per request, inside the noise of a local request (`docs/perf/auth.md`).

## options
- ask supabase who each token belongs to: a network call on every request.
- check the token in the api against the project's published es256 key: no call once the key is cached.
- keep supabase's default cookies, readable by page scripts, or make them httpOnly and hand the browser only the hour-long access token.
- put the run trace's token in a signed url, or read the stream with fetch and send the header.

## decision
check tokens locally against the cached key, httpOnly cookies with every supabase call on the server, the stream read with fetch (adr-0006). the workspace id is the auth user's id. the demo is an anonymous sign-in plus a seeded workspace, and can be kept by adding an email.

## result
every signed-in route refuses a missing token, a token from another key, one with the wrong audience or issuer, an expired one, the anon key, and a public key reused as an hmac secret (tests). the demo seed went from 405 ms to 122 ms on the hosted database once its inserts were pipelined.

## what needed care
1. **made-up key ids.** fetching the keys again for any unknown key id would let anyone make the api fetch on every request. it refetches at most once a minute.
2. **a deleted workspace and a live token.** the token stays valid for up to an hour after the workspace is deleted. the account row is made only by an explicit call after sign-in, so ordinary requests with that token get 401 instead of a fresh empty workspace.
3. **an outage must not sign people out.** the web app signs out on 401. when the keys cannot be fetched the api answers 503, not 401.
4. **supabase's built-in email only reaches the project's own team, two an hour.** magic links for anyone else need an smtp sender.
5. **the default magic link only works in the browser that asked for it.** the server keeps half of the exchange in a cookie, so a link opened in another browser fails. the first real test hit exactly this. the email templates now send a token the server checks on its own, and the callback accepts both kinds.
6. **"check the address" was a lie.** every failed send said the address was wrong; the real cause was the smtp username. the page now says the email could not be sent, and the server logs supabase's reason.

## lesson
- write the cross-tenant test before changing who a request belongs to: it is the only thing that says the change kept every door shut.
- a list of what a route may return is only a check if adding a route without updating it fails a test.
