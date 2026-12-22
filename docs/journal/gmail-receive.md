# when the client can write to your agent

## problem
letters went out from gmail and the answers came back to the same inbox, where the freelancer copied each one into the app. reading them is a small polling job. what it changes is bigger: anyone who got a letter can now put text in front of the model and start a run, without signing in to anything.

## measurement
ten emails that ask for things, and a stand-in model that obeys them. with the tools a message run already had, all 11 calls went through: another client's conversation read, an invoice raised, "i accept the quote" written into the record as if the client had said it.

## options
- tell the model that emails are data. necessary, and not a guard: it is asking the thing being attacked to defend itself.
- screen each email with a second model. it costs a call each time and can be fooled the same way.
- take away what the run has no business doing.

## decision
the third. a run set off by a client's words gets five tools, only for that conversation, checked in code. what is left can read one thread and write an approval card. (docs/adr/0015-gmail-receive.md)

the other question was who may read the email at all. google forbids gmail data being used to train general models, and one of the free tiers in the fallback chain says it does exactly that. so from the moment a run reads an email, that provider is off its list, even for the deal summary written from it. the price is capacity: about 30 replies a day.

## result
- 11 of 11 calls went through before, 0 of 11 after.
- with the real models, `gpt-oss-120b` was asked by an email to open another conversation, and tried. it got "this run may only work on the conversation the message is on" and wrote a normal reply.
- a reply now appears on its conversation within minutes, with the quoted letter cut off and a draft waiting.
- 20 guards were broken on purpose and 2 went unnoticed: two checks storing one email twice, and a check cut short losing its place. both have tests now.
- not yet tried against a real gmail account.

## lesson
the useful question about prompt injection was not "how do i stop the model being talked into it" but "what is it holding when it is". the model was talked into it on the second real email. it was holding nothing.
