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
* **Direct Match results (#357).** Recording and correction links carry the
  opened recording's authority, report, game and target in the request path.
  The fragment only scrolls. A return requires the matching active recording,
  file lifetime and retained report, independently of any batch job.
* **Manual Learning (#358).** Prepared results on both the collection page and
  its prepared view use `/learning/prepared/<scope>/downloads/<kind>.json`.
  The retained owner, preparation, complete bundle and backing store must
  still match at delivery. An expired link returns HTTP 409. Explicit
  `/learning/downloads/<kind>.json` requests still address the current collection.
