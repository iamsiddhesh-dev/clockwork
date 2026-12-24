# adr-0024: the front page is its own static page, shown at / by the proxy

status: accepted · date: 2026-12-24

## context
a signed-out visitor to `/` was sent to the sign-in form, with nothing to say what clockwork is. google also asks an app that reads gmail for a home page and a privacy policy that open without signing in. `/` already has a job: it sends someone signed in to today, or to setup. so one address has two answers, and which one depends on a cookie.

## decision
the front page is built once at `app/welcome` and served as a file. `proxy.ts`, which already reads the session on every request, answers a signed-out `/` with it by a rewrite, so the address stays `/`. `/welcome` itself redirects to `/`. signed in, `/` works as before.

`/privacy` and `/terms` are static and open to everyone. their bar only leads home: a "try the demo" there would replace the session of someone signed in who came to read. who runs the site and where to write are in one file, `lib/operator.ts`.

the product shown on the front page is made of the app's own classes with sample rows, not pictures of it, so it follows the app's look when that changes.

## rejected alternatives
- **choose in `app/page.tsx`:** reading the cookie there makes the page rendered on every visit, for words that are the same for everyone.
- **redirect to `/welcome`:** a second address for the home page, and one more round trip before anything shows.
- **a separate site:** a second project to deploy and a second copy of the look, to say what the first one does.
- **screenshots of the app:** lighter, and wrong the first time a screen changes.

## consequences
- the page cannot know anything about the visitor. it does not need to.
- a new public page has to be added to `OPEN` in `proxy.ts` and, if it has no sidebar, to `BARE` in `components/shell/app-shell.tsx`.
- what `/privacy` says is what the code does. a change to what is stored, sent to a model or read from gmail has to change that page in the same pull request. nothing checks this.
