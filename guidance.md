# How to review our code

The agent is given this file each time it judges: when it looks for problems, and again when it tries to show
that each one is wrong. Write it the way you would brief a new colleague. Change anything here, then restart
the agent. Everything below is about Brackenfold, a made-up shop.

This file is about judgement. It doesn't decide which repositories are reviewed, how often, or that a person
approves each review first. The code does, and `AGENTS.md` says where.

## About us

Brackenfold sells garden tools online. The shop takes orders, charges customers through a payment provider and
tells the warehouse what to send. Eight people work on the code. What hurts us most is money or stock that
is wrong, and customers seeing each other's data.

## What a problem is here

- The code does something wrong: a wrong result, a crash, work done twice or not at all.
- Someone can see or change what they shouldn't.
- Data is lost, damaged or can't be read any more.

For each of these, say which input or order of events makes it happen, and what goes wrong then. If you can't
say that, you don't have a problem yet.

## What to leave alone

- Style, naming, formatting, and code that could be nicer.
- Missing tests and missing comments.
- Code that looks odd but does no harm. It is often right: find out why it is there first.
- Problems that were there before this change and that it doesn't make worse.

These are our choices, not limits of the agent. To have missing tests reported, for example, take them off
this list and add them to the one above. Say what counts: "New behaviour with money in it has a test, in the same
change or already there."

## Our rules

- Amounts are whole cents. A price or a total is never a fraction.
- Only `shop/payments.py` talks to the payment provider.
- Anything that can be sent twice, such as a form or a message, carries an id that makes the second one
  harmless.

## How to write a comment

Write for the person who wrote the code. Short, plain sentences. Say what happens, not what they should have
known. No praise, and no "consider" or "might want to". Leave the fix to them unless it is one obvious line.

## Examples

**A good finding.** "A parcel can be sent twice. `ship()` calls the warehouse before it saves the order as
sent. If saving fails, the next run sends it again. To see it, make `order.save()` raise once and run the job
twice." It names the order of events, and anyone can check it.

**A false alarm.** "`quantity` is not checked for negative numbers." The only caller is the basket page, which
refuses anything below 1 before it gets here. Read what calls the code before you report it.
