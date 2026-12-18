# Share links: ending one, and what a link carries

<!-- topic: share_links -->

A share link is a public page of a strategy, a backtest, a paper run, a live run, a study or a screen, made with
`keel_share_create` or in the Keel web app. Anyone with the link can open it, no login needed.

## Ending a share link

Keel's shares page, `/share-links` in the Keel web app, lists every link the account has made, of every kind, with
its state and dates, and ends any of them with End. An ended link stops working; what someone already opened or
copied stays with them.

On the CLI and the local server, `keel_shares_list` lists the same links and `keel_shares_end` ends one by its id or
the link itself (`keel share list`, `keel share end <share id>`). The hosted connector lists them with
`keel_shares_list` but does not end them: a link is ended on the shares page.

A strategy's links are also listed on the strategy's page, and a paper run's, a live run's or a study's link on that
run's or study's page, each with its own way to end it.

## Ending a link at a set time

`expires_at` on `keel_share_create`, a future ISO 8601 instant with a timezone, ends the link at that time. A link
made without it does not expire until it is ended.

## What the ref in a link is

`ref=<code>` in a share link is the referral code of the account that made it: someone who opens the link and signs
up within 30 days is credited to that account as a referral (the first referral link a browser opens counts). The
page opens the same without it.
