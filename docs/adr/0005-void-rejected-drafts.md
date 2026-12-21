# adr-0005: rejecting a quote or invoice card voids its draft

status: accepted · date: 2026-12-21

## context
drafting a quote writes the quote as `draft` and an approval card. rejecting the card left the quote `draft`, and a deal with an open quote cannot be quoted, so the deal was stuck for good. invoices had the same shape.

## decision
reject sets the draft to `void` in the same transaction as the card, locking the approval then the quote or invoice. a migration voids drafts that no card can still send.

## rejected alternatives
- delete the draft: the rejected card points at it, and an invoice number that has been on screen could be issued twice.
- mark the quote `declined`: that means the client said no, and it loses the deal.
- let a new quote replace an open draft: the old card would still be approvable, and would send a quote that had been replaced.

## consequences
- quotes gain the status `void`, shown on the money screen. the column has no check constraint.
- invoice numbers have gaps.
- a rejected pitch leaves its posting `pitched`. it blocks nothing in the api, and was left alone.
