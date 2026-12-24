# reading all of it, looking for what the tests let through

## problem
the rebuild added a queue, an outbox, a model gateway, two-way gmail and a new web app in a few days, each part checked by its own tests. 760 of them passed. the last bug found before this was a deadlock that one test in ci happened to hit. nobody had read the whole for what the tests could not say.

## measurement
every module of the api, the worker and the web app was read for bugs, not style. a suspicion did not count until a test or a small script failed because of it. one never did: a crash in the email reader that looked certain on the page. its test passed the first time, and was kept.

seventeen were real. sixteen failed on demand first; the last was two job names the web did not know, found by comparing two lists.

- **what a stranger could reach.** the api would read a page at any address it was given, its own machine included, and an anonymous demo visitor could give one. an email with an unusual charset, or one that named a message gmail will not look up, stopped the mailbox: every later answer waited behind it.
- **what the freelancer had decided, undone.** scoring a lead put a dismissed one back on the list. a quote's total was replaced by a guess. a check-in moved while its job ran went back to the job's date, and one asked about a quote that was already answered.
- **timing.** a reply could be saved just after the run meant to read it had started, and so go unread. a spam verdict was saved apart from what it changed, so a crash between the two asked the model again.
- **whose session.** logging out while the page was asking for its token kept the old one for the next person, up to an hour. another open tab kept it in any case.
- **input nobody's form sends.** a malformed id was a server error. so was a number that is not a number, twice: the reply refusing it could not be written either.

## options
for each: fix the one place, or change what let it happen.

- the addresses: a list of names to refuse, or a check on the address the connection is really made to.
- the overwritten decisions: read the row again before writing, or put the condition in the write.
- the malformed ids: check them in each route, or answer once for all of them.

## decision
the second each time. pages named by others go through one transport that checks where it is connecting (adr 0025). a write that follows a slow model call says in its own `where` what it expects to find. a malformed id is answered in one place.

## result
- 17 bugs fixed, 16 of them with a test that failed before.
- the ten type errors are fixed, and ci now fails on a new one. it had reported them for the whole rebuild and nobody had to look.
- 13 npm advisories, one critical, are down to 0. all but one were in tools that check the code, not in what is served; that one runs when the site is built.
- about 380 lines went, and 200 of tests: a dashboard route no page had read since the redesign, which its own tests kept looking alive.
- what was looked for and not found: a way around the yes, a read across workspaces, or two transactions taking locks in the wrong order.

## lesson
most of these sat between two parts that were each right: a job that waits hours, and a person who changes their mind meanwhile. the tests asked whether each part did its work. few asked whether the work was still wanted when it was done.
