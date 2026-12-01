# Recording the bidding sequence

In Live play or Retrospective recording, open an individual game, a Cent game
or a started 36er position. In **Bidding sequence**, record each action as it
happened. The name at the prompt follows that game's seats, including rotation.
Each submission saves one action. Stop between any two actions, close the app
and resume at the next player. After the auction, see
[Preparing a game after pickup](pickup_comparison.md). When the sequence is unknown, use **Short entry**
to record the declarer and final bid instead. Opening an older short record
does not change its bytes or fill in a sequence.

## Rules and declaration

The authority is the [November 2022 ISkO](https://dskv.de/app/uploads/sites/43/2022/11/ISkO-2022.pdf),
§§3.3.1–3.3.8 and the game-value table on printed page 44.
Middlehand bids to forehand; rearhand then bids to the remaining player.
The bidder can pass or name any higher legal game value from 18 through 264;
the listener can pass or hold precisely that value. For example, starting at
35 records one bid, with no implied bid of 18. A pass is final within that
account of the auction. The last remaining player gets the game at the highest
spoken value. If both challengers pass immediately, forehand must still choose:

| Forehand action | Recorded outcome | Declaration |
| --- | --- | --- |
| Take | Forehand takes an unbid game; no spoken value | Effective minimum 18 |
| Pass | Passed out; no declarer or bid | None; no plays or settlement |

The existing game-type, Hand, announcements, Skat and discard controls still
record their own facts. In complete capture the declaration uses the derived
winner and value. Short entry retains the previous declaration validation.

## Persistence and correction

* Individual and Cent games use the Session accepted log. A `record_bid`
  Command has `command_version: 2`, the acting `player_id`, `action`, and
  `value` (null for `pass` or `take`). A log containing such a command has
  State and projection version 2 unless a version-3 pickup was also accepted.
  Replay derives both the turn and outcome.
  A prefix containing only version-1 commands keeps its original representation.
  The [public Session API](public_session_api_v1.md#versions-and-options)
  exposes all supported versions through `get_session_api_version_info_v1()`.
  Its `RecordingCommand` union includes `RecordSessionBidCommandV2`, which can
  be constructed with the public `BidAction` or parsed from a command mapping.
* Match Workspace slots with bidding use `match_workspace_slot_version: 2`.
  Version 3 represents an explicit pickup; version 4 additionally records the
  original ten that were present when the perspective player actually chose
  Hand or pickup after a recorded auction. Later hand entry cannot populate
  that observation. Older slots remain readable in their original wire shape;
  discovery and resume use the existing enclosing Workspace document.
  The ordered `bidding` entries retain only the actor's then-known perspective
  initial hand, or null. A passed slot keeps its pre-play facts in `passed_game`
  for correction, while the existing passed-deal representation counts the
  position. Slots without either observation retain version 1. The existing enclosing persistence
  documents, canonical fingerprint inputs and optimistic atomic saves apply.
* A correction changes the recorded account, not the moves permitted at the
  table. Select the erroneous entry. Valid subsequent actions are replayed.
  Removing a conflicting continuation requires confirmation. Session replay
  stops at the first rejected command; Match validates the whole candidate
  before saving it. A corrected Match retains its identity, seats, timecode,
  original Skat and independent initial-hand evidence. A conflicting
  declaration and its dependent discard/play/annotation facts must be recorded
  again. A stale form must be reopened.
* Bidding uses public observations only. Session knowledge at an action is
  bounded by its log prefix. Neither later hands nor later Skat/discards are
  inputs to the bidding turn. No card Decision Checkpoint, analysis, Learning
  selection or generation is created by recording a bid. Previously executed
  evidence remains associated with its original saved source.

## Advice from the original ten (#339)

Enter the perspective player's ten cards before bidding. **Start Live help**
uses the saved effort for this game. Record each bid separately. If another
player speaks, the next comparison uses the new prefix. When the perspective
player wins, the same control changes to Hand versus pickup. Only recording an
actual pickup advances to [post-pickup preparation](pickup_comparison.md).
Stop, edit, or continue recording while advice runs. The native status link
also works without JavaScript.

The comparison uses common random deals, a seeded general bidding policy and
observation-limited card play. An opponent's bid can make some deals more
likely in the sample; it never rules out a hand. After a candidate action,
the next player bids or holds within a heuristic ceiling based on their ten,
or passes. Only a player who picks up sees the sampled Skat when choosing a
game and two discards. Hand candidates include Suit and Grand with their legal
announcement chains, plus supported Null Hand and Null Ouvert Hand. Overbid
Null replacements are outside this model. Public bids, estimates of winning
and tied actions do not identify the real deal or prove a recorded mistake.
The highlighted action and highest competitive bid apply only to this turn.
The separately labeled original-hand assessment does not supersede them.

| Recording | What the comparison can establish |
| --- | --- |
| Individual | Mean acting-side signed settlement. Passing can lead to defense, with its own signed result. Only a passed-out deal has no game settlement. |
| Cent | Mean personal EUR net from the saved round, relative seats and tariff when every posting is established. Otherwise, compare all actions on personal gross transfers **before fees** and state the unresolved postings. A passed-out game has zero game transfer but no established net posting. An incomplete common sample gives no ranking. |
| 36er | Earlier settled table results establish points, own losses and remaining opportunities. Live can also use its bound saved game-position context, including confirmed participation and the next applicable own-loss fee. Without a prize model the app shows a conditional hand assessment and unranked game-point outcomes only. See the [field evidence boundary](empirical_tournament_scenarios.md#original-ten-decisions-and-the-ordinary-table). |

Under **Analyze**, select a recorded own action, one game, or the applicable
series. Starting a comparison is explicit. Session replay stops immediately
before the actual command; Match uses the saved hand at the action. Current
external tournament terms are not attached retrospectively to an older bid.
An original includes the observed action, model, prefix, source, settings,
common-deal count and exact numerical results. Its Request and Result remain
downloadable. Automatic Learning uses eligible selected originals, not Live
proposals. Changing the recording does not transfer a prior selection.

## Installed follow-up for #339 (not executed)

1. **German individual game.** Use middlehand and `CJ SJ C10 C9 CA C8 HQ DA
   D7 SK`. Start Live help once. Record 18, forehand passing, then rearhand
   bidding 40. Compare the earlier bid choices with **hold 40 / pass**, record
   the actual choice and check the phase change. No particular ceiling or
   reversal is prescribed.
2. **English rotated Cent game.** Use the second game of a three-player EUR
   round with the established EuroSkat one-cent tariff. As rearhand use
   `S8 SK C8 D7 D9 DQ S9 CQ S7 D8`, middlehand bidding 18 and forehand
   passing. Check the named player and the personal objective. Record 20,
   then middlehand passing; inspect Hand versus pickup. Stop one running
   comparison using native controls. The saved-round Live Quick regression
   completed 25 common deals and recommended pass at EUR −0.1576 **before
   fees**: the winning defender's fee allocation was not established.
   Separately, the four-deal fixture has complete net transfers: EUR −1.30
   for bid 20 and EUR −0.365 for pass. These are different samples and bases.
3. **Narrow game 35.** `original_ten_game_35_records()` in
   `tests/test_empirical_tournament_scenarios.py` builds two synthetic Workspace
   documents with 34 completed positions: **784** and **1380** personal points,
   zero prior own losses and two positions including the current game. For a
   disposable Live import, pass `record_pass=False` and serialize each
   `doc.to_dict()` as JSON. Open each in a separate data home (same Match
   identity). Start Live help, record the game-35 pass, review the actual decision,
   open its original, inspect Learning selection, then return to that game.
   Check the score context, any eligible next-loss fee and the explicit missing
   prize basis. There should be no recommended monetary action. This ordinary
   workflow does not accept the outstanding expected-personal-net requirement.

## Historical narrow installed scenario for #337

Using a fresh local data home, use German Live play and English Retrospective
recording. In an individual game enter a jump, hold and pass; restart between
actions and finish the declaration. In a rotated Cent game enter three passes,
advance to the next dealer, reopen and correct the last pass to a take. Check
the original accounting receipt and saved effort. In a rotated Match position,
enter a full auction and a declaration with cards; change an earlier bid,
first declining then confirming removal of a conflicting continuation. Verify
stale tabs cannot save, earlier evidence/downloads still identify their
original source, and no evaluation or Learning starts. Reopen a short record
without edits and compare its bytes. Use keyboard-only submission at narrow
width. This is the maintainer's installed scenario after exact-main acceptance;
#208 and the remaining decision-chain work are separate.
