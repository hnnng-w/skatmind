# Observed EuroSkat recording and completion

In Live play, the individual Session, the current game of a Cent round and the
selected game of a 36-game Match offer the same three groups immediately below
the card buttons. Live help can be on or off. The operator records what the
players actually did. Each group occupies its own row; exposed cards are
read-only suit and rank symbols with localized accessible names. Proposal
and response buttons identify the player by name and add the seat when needed:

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

Suit and Grand reconcile the supplied Matador count with proven ownership:
initial hands, play actors (not trick winners), Skat, discards, exposed cards
and exact ownership complements. A gap in the top-trump sequence is not proof
that a card was absent. A proven count can fill a blank for scoring. An entry
conflicts only if neither the with nor the without sequence fits the known
cards and the 12 declarer / 20 defender ownership limits. Each direction
includes the first opposite trump if present, counting each card once.
For instance, owning CJ and SJ rules out one even if HJ is unknown. A known
ten-card hand containing CJ as its only jack rules out four in Grand:
the other three jacks cannot all fit. This does not establish a shorter run.
On conflict the outcome and trace remain visible, but settlement
and contributions wait for explicit declaration correction. For example, a
Grand at 18 with declarer CJ, defender SJ and an accepted defender gift has
two recorded cards and no completed trick. Correcting 2 to 1 establishes +96.

Normal Session completion still requires the explicit finish action after
the thirtieth card. After completion, original Skat and final discards can
be saved separately, including from the defender perspective. They can overlap;
a played declarer card can belong to the original pickup but not the discards.
Hand games have no discard editor. Each save advances the existing recording;
it does not revise an earlier decision checkpoint or run analysis.

The Live completion panel leads with the observed winning party and signed
game value when known. The smaller contract line names the declarer. The end
reason and recorded card and trick counts distinguish actual play from a
gifted remainder. Overbids and missing settlement facts remain visible.
Original Skat and, in pickup games, final discards have separate inline
editors. Details and corrections retain the observations, trick evidence and
decision inspection. A bound Cent game's primary link goes to the round
accounting; only its existing continuation form can open the next game.
A completed Match game keeps its next unfinished game and overview links.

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

## Three presentation checks for #345

These are separate, already-prepared homes. Open one at a time with the
installed candidate, on the same machine and at the original path:

```powershell
$cases = Join-Path $env:TEMP 'opencode\345-correction'
skatmind app --data-root "$cases\match\managed"
# After stopping that app:
skatmind app --data-root "$cases\session\managed"
# After stopping that app:
skatmind app --data-root "$cases\cent\managed"
```

| Home | Entry in the authenticated app | Limited presentation check |
|---|---|---|
| `match` | `/matches` → open the saved Match → `/matches/position/1#match-recording` | Hearts, trick 2. Below the playable cards, inspect the nine read-only exposed cards, the unanswered proposal from Alex (forehand), the two named responses for Clara Winterfeld-Sommer, and the separate remainder gift by Alex (rearhand). Leave the proposal unanswered. |
| `session` | `/sessions` → open the saved game → `/sessions/current#session-recording` | Null Hand: declarer wins, `+35`, defender gift accepted, zero cards and tricks. Original Skat is not recorded; there is no discard row or primary analysis action. Open **Details and corrections** and follow the decision-inspection link to see why there was no card to review. |
| `cent` | `/cent` → resume the saved round → `/sessions/current#session-recording` | Grand Hand: declarer wins, `+72`, 24 plays, eight completed tricks; two remaining tricks gifted to the defenders. Inspect the original-Skat editor. **Go to Cent round** goes to `#accounting`; **Open analysis** is secondary. Inspect the game-2 continuation and separate round amounts. |

Use the Cent home **in place**; the round is bound to the identity of its
original Session file. These checks require no new game, analysis, pair save,
proposal response or advancement to the next game.
