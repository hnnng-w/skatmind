# Restored choices and bound returns in the local app

* **Match batch review (#355).** A rejected Start and a language return restore
  the exact participant option. The selector uses a reserved, source-bound key
  for IDs that could exceed the form budget, collide with that key space or
  change in HTML transport. Only the current recording's options are accepted.
  An unavailable choice requires reselection. The recording perspective stays
  fixed; other participants have card-only review.
* **Comparisons (#356).** A Match or Session overview reached from an original
  shows one snapshot. **Refresh progress** reloads that signed overview, including
  its original row and run. A superseded run or replaced originating result
  expires the link. Ordinary watched pages publish changed rows and counts
  together only when their result revisions match.
* **Saved analysis navigation (#362).** A saved list or original uses the
  evidence decoded by one strict archive snapshot, in manifest order. A signed
  Session comparison must still contain the exact originating card, pickup or
  auction row. The recording, run and projected progress must stay current
  through delivery. A valid original remains readable independently if its
  return context has expired. The decision page checks the saved receipt and
  its selection control against the same manifest, even when the displayed
  decision differs from the one that produced the receipt.
  Each response has its own final integrity check. Neither a preceding POST
  nor another page supplies authority for a redirected GET.
* **Direct Match results (#357).** Recording and correction links carry the
  opened recording's authority, report, game and target in the request path.
  The fragment only scrolls. A return requires the matching active recording,
  file lifetime and retained report, independently of any batch job.
* **Manual Learning (#358).** Prepared results on both the collection page and
  its prepared view use `/learning/prepared/<scope>/downloads/<kind>.json`.
  The retained owner, preparation, complete bundle and backing store must
  still match at delivery. An expired link returns HTTP 409. Explicit
  `/learning/downloads/<kind>.json` requests still address the current collection.
* **Analysis selection (#360).** A Learning choice submitted from a Match or
  Session batch original belongs to its signed recording, run, applicable game
  and participant, decision and exact evidence. The server checks that origin
  on admission and again at publication. It holds the recording and checkpoint
  authority through the manifest comparison and atomic replacement. A superseded
  run, busy final fence or replaced recording (even an identical copy) rejects
  the choice with HTTP 409. No stale choice is retried. Direct-result forms
  retain their own origin checks. Independent saved originals still address
  archive evidence; changing membership never rewrites those originals.
* **Live downloads (#360).** Session links identify the displayed execution;
  Match links identify the retained report. Their current recording and
  artifact must still be authorized when successful response headers commit.
  The immutable body may then finish without holding product locks. Read-only
  delivery checks canonical content, so an identical external replacement alone
  need not invalidate it. Application locks order cooperating in-process edits;
  the shared checkpoint lease also orders cooperating batch writers across
  processes. Neither prevents arbitrary external writes to recording files.

## Recording capture and display (#367)

Each event-page capture uses the strict recording document returned by its
own direct-child and active-fingerprint check. Accounting takes a separate
capture under the recording lock: the selected game, journal or attached
sources may have changed since event rendering. Each capture still resolves
the other bound sources and derives its own form selection. Accounting reads
its own journal and verifies Cent membership and file identities. A failed
panel supplies no authority to another panel, action or delivery guard.

In development loopback HTTP, ordinary unbound Session and Match recording
pages went from four active recording loads to two. Bound games can still
require additional discovery, strict fact reconstruction and Cent checks.
The chooser strictly loads each ordinary unbound recording once. Discovery
summaries never supply opened documents. Opening, the redirected GET and
final delivery retain their independent freshness checks.
