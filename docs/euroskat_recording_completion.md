# Observed EuroSkat recording and completion

In Live play, the individual Session, the current game of a Cent round and the
selected game of a 36-game Match offer the same three groups immediately below
the card buttons. Live help can be on or off. The operator records what the
players actually did:

* **Expose the declarer's hand.** Save the complete remaining hand once. If the
  recording already identifies that hand, the button needs no card selection.
  The public hand shrinks as cards are played.
* **Record a defender's gift proposal.** Neither prior exposure nor knowledge
  of the declarer's hand is required. Only the other named defender can answer
  that proposal, at the same play boundary. Record the next card normally if
  there was no answer. The old proposal stays unanswered in history; a new
  proposal can be made and answered at the new boundary.
* **Record the declarer's gift.** In Suit or Grand the defenders receive the
  rest; the declarer keeps tricks already won. In Null this action is a
  concession. A confirmed defender gift wins Null for the declarer. A Null
  already lost by taking a trick cannot subsequently be won by a gift.

Suit/Grand completion distinguishes the observed prefix, the still-open trick,
the awarded tricks and the two scoring cards. For example, after four plays,
one trick is complete. The award covers nine tricks (27 cards), **including**
the fourth card. Original pickup cards do not add another pair of scoring
cards. An unknown pair may leave the exact points open even if the contract
outcome is already certain. Null has an observed winner and a separate
settlement status, with no awarded future tricks or card points.

Normal Session completion still requires the explicit finish action after
the thirtieth card. After completion, original Skat and final discards can
be saved separately, including from the defender perspective. They can overlap;
a played declarer card can belong to the original pickup but not the discards.
Hand games have no discard editor. Each save advances the existing recording;
it does not revise an earlier decision checkpoint or run analysis.

Session state, command and projection version `4` are selected by an accepted
`record_euroskat_observation`; older command histories retain their versions.
A Match observed game with observation history uses observed-game version `2`.
Responses reference the one-based index of the actual proposal. This recording
extension is distinct from historical structured concessions and continuations.

Current Session and Match advice and recorded Match decision review fix the
exposed hand in compatible worlds from its recorded boundary. Later requests
remove played cards; earlier decisions retain their original information. A
non-Ouvert Position carries `exposed_declarer_cards` with public-hand source
`observed_declarer_exposure`. Older frozen requests remain immutable: a
checkpoint that omitted a then-public hand no longer matches replay of that prefix.

An accepted defender gift or a declarer's gift before a checkpoint's local
play ends that decision without a card to review. A gift after the play leaves
its card and revision available. Bound sources compare settlement evidence by
seat, play prefix, actual actions and cards; the same game counts once even
when its Session-local number differs from its Match position.

The shared native Suit card buttons show available Jacks (`CJ SJ HJ DJ`), other
trumps, then the remaining printed suits in clubs, spades, hearts, diamonds
order. This is display order only. Grand, Null and advice ranking keep their
existing order.

## Six prepared maintainer retest boundaries

`scripts/prepare_euroskat_recording_cases.py --output <new-directory>` prepares
six independent synthetic `managed` homes using the development source. The
destination must not already exist. Open the relevant prepared home **in
place** and reopen the saved recording. For the Cent case use Resume from
Cent-Skat; copying its Session file invalidates its file-identity receipt.
For a repeat run, generate into a new directory. No case requires an
existing personal data home.

| Prepared home | Starting point | Action and expected observation |
|---|---|---|
| `01-individual-unanswered` | Hearts, defender perspective, one card recorded; declarer hand unknown | Record either named defender's proposal. Without answering, record ordinary cards across the trick boundary. The earlier offer stays unanswered, without an exposure. Make a new proposal and accept as the other defender. Check actual plays and the awarded remainder. |
| `02-hand-normal-finish` | Hand Grand after 27 plays, known declarer hand | Expose the remaining hand in one action. Finish the last trick with `C7 HQ D9`, then explicitly finish the recording. Save original Skat `D8 D7`. No discard editor is offered. Reopen and check all 30 plays. |
| `03-cent-already-won` | Bound Cent Hand Grand; eight tricks recorded, declarer has 66 captured points | Give the remainder to the defenders. The declarer keeps the win. Save `D8 D7` as original Skat. Check 66 final points, signed value `+72`, and the existing Cent continuation controls. |
| `04-match-exposure` | Selected Hearts game, plays `DA DK DJ`; defender perspective | Expose `CJ SJ HJ CA C10 CK CQ HA H10` inline, then record `CA`. Record a defender proposal and the partner's acceptance. Save original Skat `DJ D7` and discards `D7 C7`. Check the 27-card award, 120 points, signed value `+90`, and next unfinished game 2. |
| `05-null-defender-gift` | Null Hand; unanswered defender proposal, no play | Accept as the other defender. The declarer wins, signed value `+35`, without a played trick or points award. |
| `06-null-ouvert-concession` | Null Ouvert Hand, no play | Record the declarer's concession. The declarer loses, signed value `−118`, without partner confirmation or future plays. |

Within cases 05 and 06, a saved snapshot awaiting the first local card counts
as ended without play after the gift. Case 04's recorded decisions use the
exposure only from the boundary after `DA DK DJ`, with `CA` removed after
its play.
