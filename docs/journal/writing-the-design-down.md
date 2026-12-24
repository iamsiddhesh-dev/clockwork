# the docs had drifted, and so had the comments

## problem
the app had been rebuilt piece by piece: a queue, an outbox, a model gateway, gmail. each change had its own decision record. nothing showed the whole, and the readme still described parts of the old one. the design pages had to be written from what the code does now.

## measurement
the old pages were checked against the code first.
- the architecture picture said no email was sent. it had no queue, no outbox and no gmail.
- the steps for trying the app used names of buttons that were gone, and one button that only the demo workspace has.
- the setup told people to paste the database files in by hand, which stops the migration script from working afterwards.
- the list of routes at the top of `api.py` had one that no longer existed and was missing 19. it still said that no email is read, and described a sign-in header replaced long ago.
- one decision record said two functions may step past row level security. it is 12.

## options
- correct the old pages line by line.
- write from the comments and the decision records, which are closer to the code.
- write from the code itself, and use the rest only to know where to look.

## decision
the last, with one page for the whole and one for each of the five parts that are easy to get wrong: the queue, the gateway, the agent loop, the outbox and sign-in. the pictures are text in the same file, so a change to one shows up in a diff. the old picture was a file nobody could edit in place.

## result
- six design pages and 11 diagrams, each diagram drawn once to see that it reads. three had labels on top of each other and were cut down.
- numbers in the readme link to the page that says how they were measured, and what was not.
- the rule was needed. the first draft said that everything reads the time through one function, the virtual clock. that came from the comment at the top of the clock's own file, which also said a check enforces it. five other files read the real time, rightly, and there is no check. the page and the comment are both corrected.

## lesson
a comment is a claim about the code, made on the day it was written. a test would have failed when it stopped being true. a comment just stays there, sounding sure.
