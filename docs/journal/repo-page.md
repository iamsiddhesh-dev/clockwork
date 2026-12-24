# the front of the repository

## problem
the code had been rebuilt and the page about it had not. the description still named a framework that was gone, three topics were for things no longer used and one was misspelled. the readme had no picture of the app.

## measurement
- topics that were wrong: `strands-agents`, `litellm`, `hackathon`, and `invocing` for invoicing.
- pictures in the readme: none.
- the six steps under "try it" were clicked through on the live site. all six worked. two things were off: a button had another name, and an approved pitch took up to a minute to show under clients, which the steps did not say.
- the four leads in the demo had made-up job links. two answered 404, one led to an unrelated post and one only redirected. each sat under "open it on hacker news". a link check would have marked the leads with dead links as gone.

## options
for the links:
- point them at real postings. real postings close, and then the demo is wrong again.
- keep them and have the link check skip demo rows. the dead link stays on screen.
- give the demo leads no link.

## decision
no link. the postings are made up, so there is nothing to open. the check now passes over a lead that has no link instead of marking it "couldn't check".

## result
- the readme has a short clip of an approval and two screens, recorded from a local build with the demo data.
- demo workspaces made from now on have no dead links.
- the diagrams all draw on github. one failed once in a narrow window and drew on a reload.

## lesson
following your own instructions on the live site finds things that tests with stand-ins cannot: the stand-ins never open the link.
