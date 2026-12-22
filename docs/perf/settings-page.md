# settings page load

2026-12-22. production build on a local stack, seeded workspace, median of 6 loads after the first.

| | before | after |
|---|---|---|
| settings, full load | 1,237 ms | 65 ms |
| building the time zone list, first time | 1,234 ms | 164 ms |
| the same list again within the hour | 979–1,234 ms | under 1 ms |

every other page measured took 10–59 ms before (overview 59, opportunities 49, approvals 30).

## why

the profile form lists 418 time zones, in order of their offset. the sort built two `Intl` formatters for every comparison, thousands in all, on the server for each load and again in the browser. each offset is now read once per zone, and the list is kept for the hour. the lists before and after are identical on the three dates compared.

## not measured

the hosted app, and the time the list takes in a browser.
