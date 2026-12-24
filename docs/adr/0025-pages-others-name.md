# adr-0025: pages named by others are read on the public internet only

status: accepted · date: 2026-12-24

## context
the api reads pages at addresses somebody else gives: the portfolio link typed at setup, and the link of each job posting. it asked for whatever it was given and followed redirects. an address can name the server itself, the network it is on or a cloud's metadata service, and an anonymous demo visitor can type one. a test reached a server on `127.0.0.1` both ways.

nor was there a limit on size. a page that never ends could fill a worker's memory.

## decision
those requests go through one transport, `web.PublicOnly`. it looks the name up, refuses if any of its addresses is not public, and connects to the address it checked. the certificate is still checked against the name. every redirect is a new request, so it is checked too. a page is cut at 2 MB and given up on after 20 seconds.

requests to services we name ourselves (google, the model providers, the job feeds) do not use it.

## rejected alternatives
- **refuse bad-looking addresses before asking:** a list of names and patterns misses `2130706433`, which is `127.0.0.1`, and any public name that points inside.
- **look the name up, check, then ask as usual:** the client looks it up again, and the second answer can be a different one.
- **do not follow redirects:** most postings and many portfolios have one.
- **an outgoing proxy:** the usual answer with a network of one's own. it is another service to run, and the host has no place for it.

## consequences
- a new place that reads an address from outside has to pass `transport=web.PublicOnly()`. nothing checks this.
- a client with this transport ignores the proxy settings in the environment.
- a page that sends its headers a few bytes at a time is held to the client's own timeouts, not to the 20 seconds, which are counted once the body starts to arrive.
