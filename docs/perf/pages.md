# pages

date: 2026-12-23. a windows 10 laptop: a production build of the web app, the api and postgres in docker (`compose.load.yaml`), a fake sign-in, the demo's rows. script: `apps/agent/scripts/load/pages.py`. nothing here is measured on vercel.

## how
- lighthouse 12, its default mobile throttling. server times are the median of 20 plain requests.
- the database is on the same machine. on vercel both projects and the database are already pinned to mumbai (`vercel.json`, `bom1`), so a near database is the truer stand-in: `docs/perf/baseline.md` had a laptop 30 ms from it.
- before and after were built once each and measured in turns, three rounds, one run a round, median. measured one after the other an hour apart, the same code differed by 0.5 s of largest paint.
- approvals and runs were given a stand-in that accepts the live connection.

## before and after

| page | lcp s | tbt ms | score | js kB | document ms |
|---|---|---|---|---|---|
| onboarding | none → 2.8 | none → 904 | none → 79 | 168 → 169 | 34 → 27 |
| overview | 3.0 → 2.7 | 798 → 653 | 76 → 80 | 155 → 156 | 39 → 37 |
| opportunities | 3.0 → 3.1 | 742 → 584 | 75 → 79 | 160 → 161 | 61 → 49 |
| approvals | 3.2 → 3.0 | 606 → 539 | 77 → 82 | 204 → 222 | 31 → 31 |
| threads | 3.1 → 3.2 | 891 → 438 | 73 → 82 | 154 → 155 | 25 → 35 |
| one thread | 3.1 → 3.3 | 582 → 537 | 80 → 78 | 157 → 158 | 33 → 34 |
| money | 3.5 → 2.9 | 981 → 625 | 69 → 75 | 159 → 160 | 47 → 50 |
| runs | 2.9 → 2.9 | 703 → 1076 | 78 → 72 | 157 → 174 | 33 → 30 |
| workflows | 2.9 → 2.8 | 832 → 372 | 76 → 85 | 153 → 154 | 32 → 34 |
| settings | 3.2 → 2.9 | 1586 → 847 | 66 → 76 | 170 → 171 | 59 → 56 |

first content paint stayed at 0.8 to 0.9 s and layout shift at 0.

## what to read in it
- **onboarding.** lighthouse found no largest paint: the form faded in from invisible behind a four-second intro. the form was usable at about 4 s and is now painted from the first frame, under an intro of 0.6 s on a first visit.
- **settings.** half the blocked time was naming every time zone, over a thousand `Intl` formatters on load. the lists are now built when a picker is opened.
- **elsewhere, no change that can be told from noise.** single runs of one build ranged about 0.3 s either way in largest paint and by half in blocked time.
- **approvals and runs** carry the realtime library, 17 to 18 kB, fetched after the page has settled.

## tried and dropped
| tried | largest paint | so |
|---|---|---|
| no blur on the background | 3.4 → 3.3 s | within noise, the look is kept |
| no fade on each page | 3.4 → 3.3 to 4.1 s | not it |
| live connection opened as a page mounts | 2.8 → 3.4 s, one run after the other | opened 2 s after load |
| live connection on every page, after load | overview 3.07 → 3.12 s, threads 3.08 → 3.32 s | only approvals and runs open it |

## not changed, and why
- **a cache for the profile and sources** (`revalidateTag`): they are read in parallel with the page's main read, so a cache would save no wall time, and a saved profile could be read stale.
- **streaming every section:** each route already sends a skeleton at once, and with a near database the whole document arrives in under 60 ms. only the two side reads that could hold a page back are streamed (approvals history, the cost line on money).

## function calls
worked out from the intervals, not measured. one tab left visible around the clock:

| page | calls a month before | after |
|---|---|---|
| approvals | 605,000 | 86,000 |
| any other | 86,000 | 86,000 |

each call also had a preflight most of the time, because its answer was kept for 5 s. it is now kept for 2 hours (checked: the api answers `access-control-max-age: 7200`). a hidden tab asks nothing.

## not measured
- anything on vercel: cold starts, latency, the effect on function counts.
- inp.
- a real supabase realtime connection. the database side is tested against a stand-in (`tests/integration/test_live_updates.py`) and the browser side was checked against another.

## the redrawn frame, today, approvals and a letter
date: 2026-12-24. same laptop and script. the first run read 3.5 to 3.7 s to the largest paint against 2.7 to 3.0 s the day before, so the old build was built again and the two measured in turns. lighthouse's chrome kept hanging, so this is one or two runs a cell and not three rounds.

| page | lcp s, old | lcp s, new | tbt ms, old | tbt ms, new | js kB |
|---|---|---|---|---|---|
| overview → today | 3.1, 2.9, 3.3 | 3.3, 3.2 | 948, 662, 1101 | 290, 207 | 156 → 180 |
| approvals | 3.9 | 3.4 | 2149 | 884 | 222 → 179 |
| money (old page, new frame) | 3.1, 3.5, 3.8 | 3.4 | 2282, 731, 586 | 255 | 160 → 164 |

a letter's page has no old one to compare with: 3.6 s, 440 ms, 227 kB (median of 3, not in turns).

- the largest paint did not get worse: on the same evening the old build was as slow. the blocked time is lower in every pair but there are few of them.
- layout shift stayed at 0. first paint went from about 0.85 to 1.0 s.
- the first version sent two fonts of 114 kB before the first paint. they are now cut to latin letters, and the full serif is fetched only for a name that needs it.
- today carries the realtime library, which overview did not.
- to do again when the other pages are redrawn, with three full rounds.

## the whole app redrawn
date: 2026-12-24. same laptop and script, now with a time limit and one retry on each lighthouse run. every page against the last build before the redesign (`9e403d6`), in turns, three rounds of one run each, median.

| page | lcp s, old | lcp s, new | tbt ms, old | tbt ms, new | score | js kB | document ms |
|---|---|---|---|---|---|---|---|
| onboarding | 2.7 | 2.9 | 568 | 532 | 81 → 82 | 169 → 163 | 32 → 39 |
| overview → today | 2.9 | 2.8 | 672 | 326 | 78 → 88 | 156 → 179 | 40 → 62 |
| opportunities → leads | 2.9 | 3.1 | 475 | 329 | 80 → 87 | 161 → 163 | 56 → 108 |
| approvals | 3.0 | 3.4 | 1335 | 621 | 69 → 76 | 222 → 178 | 44 → 104 |
| threads → clients | 3.1 | 3.4 | 381 | 524 | 85 → 79 | 155 → 179 | 30 → 49 |
| one thread → one client | 3.2 | 3.4 | 499 | 1020 | 80 → 69 | 158 → 229 | 40 → 85 |
| money | 3.3 | 3.5 | 2824 | 427 | 65 → 81 | 160 → 178 | 53 → 41 |
| runs → activity | 2.9 | 3.1 | 1501 | 418 | 69 → 82 | 174 → 179 | 36 → 49 |
| settings | 3.0 | 3.5 | 1242 | 1076 | 70 → 68 | 171 → 168 | 63 → 70 |

two pages have no old one (median of 3, not in turns): a letter 3.5 s, 442 ms, 226 kB; the intake form 2.8 s, 394 ms, 162 kB.

- **the largest paint is later on most pages, by 0.2 to 0.5 s.** today is the exception. it is in every round for approvals and settings. the earlier section read this as the laptop; in turns, it is not. first paint is unchanged at about 0.8 s and layout shift at 0.
- what is timed differs too: on the old settings page it was a search box's placeholder, on the new one a paragraph of the page.
- **the cause is not found.** the new pages send 10 kB more of fonts and styles before the first paint, which on lighthouse's connection is a twentieth of a second, not half of one.
- **blocked time** is much lower on money, activity, approvals and today. single runs ranged by a factor of three or more, so smaller differences (settings, onboarding) say nothing.
- **one client** blocks longer and sends 71 kB more: the page now holds the letter, the whole conversation and its markdown.
- **document time** roughly doubled on the pages that now read more on the server. all are near 100 ms or under, with the database on the same machine.

## the front page
date: 2026-12-24. same laptop, a production build, signed out, lighthouse 12 with its default mobile throttling, three runs. there was no page here before, so there is no "before".

| page | first content s | largest paint s | tbt ms | score | js kB | server ms (median of 20) |
|---|---|---|---|---|---|---|
| `/` signed out | 0.9 (0.9 to 1.1) | 2.9 (2.9 to 3.0) | 599 (577 to 853) | 80 (75 to 80) | 177 | 5.6 |
| `/privacy` | | | | | | 5.6 |
| `/terms` | | | | | | 7.1 |
| `/signin`, to compare | | | | | | 14.4 |

- accessibility and seo score 100. layout shift 0. the document is 11 kB sent, styles 16 kB, fonts 49 kB, no pictures.
- the largest paint is the headline. it waits for the styles and the first layout of the whole page, not for a download.
- the motion runs at 58 frames a second in headless chrome at full speed. what is off screen is not drawn, and with reduced motion nothing moves by itself.
- **not done: skipping the layout of what is below the fold** (`content-visibility`). it would shorten the first layout, and the bar's links would land in the wrong place while heights are still guesses. not measured.
- not measured: vercel, a real phone, inp.
