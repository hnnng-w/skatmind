# Review a participant's recorded Match decisions

Open an existing managed Match and choose **Review**. For a single recorded
decision, choose the game, apply the decision and explicitly analyze it. This
works before any whole-Match review exists. For a batch, choose **Review one
selected game** or **Review decisions across this Match**. Set **Player**,
objective and effort. The player defaults to the recording perspective. Choose
**Start analysis of this game** or **Start whole-Match review**.
The progress page (`/matches/whole-review`) returns
without waiting for the batch. **Refresh progress** is a read; **Cancel further
calculation** asks the worker to stop at its next evaluator checkpoint. Native
forms, links, original downloads and language switching work without page scripts.

**Open per-game comparisons** lists the selected game or all 36 slots in recording order. The table
shows simulated successes, common-world count and percentage for both the
played card and the entire equally best set. Percentages use the same localized
rounding and endpoint rules as the retained detail. Where counts tie but ranking differs, the
deciding secondary measure appears for both (exact total / common worlds).
The party is either the declarer or both defenders. These are comparisons under
a fixed policy, not proof of a mistake, winning strategy, or calibrated odds.
**Open saved analysis** opens that exact retained execution; use its Request and
Result links for the original downloads. **Back to comparisons: Game N** returns
to its game section; **Record & Live help** opens that game's recording. The
game section also links to its recording. Refresh and language changes on this
round trip do not repeat the analysis.

The archive link identifies the retained execution independently of any open
recording. Only an admitted row of the originating overview supplies the extra
return context: it binds the opened source, exact file, review run, player, game, play
and evidence identity. Both return destinations recheck that binding. If the
source was replaced or the run superseded, use the original's independent
archive view and downloads. A historical original alone never selects a Match.

For the small disposable import and the later installed orientation check, see
[Opened Match navigation](match_game_navigation.md#opened-match-navigation-issue-333).

## What gets evaluated

The card inventory follows the selected participant's stable ID through the seat
rotation. A perspective-player run also includes its existing auction and pickup
decisions; another participant's run covers card play only. Fresh direct review
selects a prepared perspective decision if available. A result-only or passed
deal, an empty slot or the unplayed suffix of a partial game contributes zero
card decisions. The existing before-card
reconstruction supplies the actor's hand, legal set, public prefix and authorized
knowledge. The observed card is retrospective comparison evidence. A sole legal
card in the full hand is a rule-only row. Suit, Grand and all four Null
declarations use the actor's party and the existing objective's settlement
limits. An unknown acting hand, missing required exposed hand, and recorded
play after the rule-determined end have their own skip reasons.

Fresh Standard uses 100 common worlds and 30 seconds per decision. Quick uses
25 / 5 seconds, More time 400 / 60 seconds. The optional seed override is under
**Technical settings**, initially closed. Leaving the seed blank or omitted uses
the same deterministic default of 0. Resume uses the frozen settings. The effective
settings retain policy `side_aware_baseline` version 1, 100,000 preparation units
and 300,000 transitions. Only completed common coverage produces a ranked
comparison. A genuine timeout, partial or cancelled execution has its own original
and coverage, never a replacement ranking. The deadline applies to evaluation,
not durable capture or archive verification.

Complete settlement is the fresh objective. An optional bid or matador assumption
is scoped to the **numbered game** and used only on decisions whose before-card
view actually lacks it. Blank required values leave an explicit gap. Selecting
played-game goal explicitly omits settlement and ignores those assumptions.
Neither choice changes the recording. Future scores, commentary, later opponents'
plays or later games are not supplied as sampling inputs.

An invalid setting or game assumption returns the Start form with the affected
control marked, its disclosure open and an inline explanation in the current
language. Correct the value and explicitly submit Start. Refresh and language
changes retain the rejected form's safe values for the same recording, file and
job. This is process-local feedback, not a saved configuration. Another rejected
Start replaces that retry; an old tab must refresh. A changed source or job is
not permission to restore earlier values or start work. Rejection and passive
views do not change progress, recordings or analysis evidence.
An accepted Cancel or Resume clears prior Match feedback under the same locks
as the control action. Its HTTP redirect does not clear feedback again: a Start
rejected after the action keeps its own retry generation even if the older
response arrives last.

## Source, persistence and recovery

* One dedicated worker and a nonblocking home-local OS lease serialize Starts
  and Resumes. Evaluation and candidate encoding run outside application and
  capture locks. Selection of an individual decision is independent.
* The bounded private `whole-match-reviews` directory contains one latest
  checkpoint per managed recording filename and a coordination file. Each
  checkpoint is at most 1 MiB. It records references for up to 360 card plays
  plus eligible pre-play decisions, at most 36 supplement groups, the exact
  source content fingerprint, file identity, settings and attempt generation.
  It uses a checked digest and flushed
  same-directory replacement. The Match document itself is not modified.
* Open the same Match after restart and explicitly **Resume review**. Viewing, language
  changes and reopening never schedule work. Resume re-admits the actual stored
  executions against the exact source, actor, decision and effective
  options. It skips complete compatible executions, including ones originally
  saved by the selected-decision workflow. Starting with a different participant
  or settings creates a new current checkpoint; original evidence remains under
  Saved analyses. Older checkpoints without a player field always refer to the
  recording perspective.
* The evaluator observer captures the actual Application invocation/execution.
  Each statistical result uses the existing `match_rollout` encoder, source,
  admission, quota, reservations and manifest CAS. A checkpoint records the
  intended identity **before** the archive commit. While saving is unconfirmed,
  the calculation may still need storing, or the archive may already contain
  the original and only the checkpoint acknowledgement is missing.
* **Resume review** can recover that decision without another calculation.
  It can acknowledge the exact committed original or retry saving one pending
  candidate held in this process. Recovery finishes work on that decision for
  this pass, even for an incomplete result. Other eligible decisions can still
  run. After restart an **uncommitted** candidate is lost and may need a new
  calculation. Storage problems may need correcting first.
* For example, if a timeout was committed but its acknowledgement was interrupted,
  the first Resume can recover the timeout. A further explicit Resume can retry
  the calculation. An ordinarily acknowledged timeout can be retried on the first
  Resume. A retry can still leave gaps. Compatible complete executions are reused
  on subsequent passes; the original timeout remains available separately.
* **Recorded decisions** includes decisions that cannot be assessed. **Processed**
  counts acknowledged references among assessable decisions. **Calculated in this
  review** includes acknowledged incomplete attempts and earlier passes of this
  review. **Adopted analyses** counts compatible results taken from other work.
  Keeping this review's own complete result leaves its original count in place.
  These counts do not measure calculations performed by the last click.
* **Comparison coverage** counts actual admitted results. A committed result may
  already be visible before acknowledgement. Retained incomplete attempts are a
  subset of the gaps and show their reason and coverage without a ranking.
  The overview validates the archive in bulk, pins its matching objects
  through delivery and rechecks the manifest, admission and source before sending
  the page. Unavailable or deleted originals do not count as comparisons. No
  archive admission is cached for the lifetime of a worker. Ordinary archive
  limits remain 16 MiB/object, 512 MiB retained/staged, 2,048 entries per family.
  Larger archives can make overview and original-detail reads expensive.
* Editing, replacing or deleting the active source blocks stale publication and
  resume. An identical-content replacement still requires a fresh Start.
  Previously retained originals keep their historical identity. Changing settings,
  restarting or switching views never rewrites their Request or Result.

## Refresh and language changes

The progress page and generic overview poll the current run's checkpoint.
An active comparison with a pending save is provisional. When the worker stops,
the browser rechecks that comparison even if the references stayed the same.
It waits for focus to leave the results before replacing them. Without scripts
or if automatic refresh fails, use **Refresh progress** and **Open per-game
comparisons**. When returning from an original, **Refresh progress** keeps the
exact return link and its recording and run checks.

Language changes preserve the original page's registered sections and safe
form values. A dynamically added game list and its game headings are outside
that page's language context. The browser can return to the top when the exact
location is unavailable. A pre-rendered overview can return to its registered
game heading. Refresh and language changes never authorize another calculation.

This is a private managed-Match workflow. It does not produce a Learning review,
change eligibility, apply tournament-money adjustments or change the evaluator.

## Historical #332 disposable verification and installed check

The source helper `scripts/verify_whole_match_review.py --output <new-directory>`
generates `synthetic-332.json` through normal Workspace persistence. The optional
`--measure` runs one Quick/played-game-goal worker followed by an authenticated
overview and original-detail GET. It records elapsed time and counts around the
real Application, evaluator, encoding, strict admissions, decodes, archive reads
and manifest update validation. Those phases are **inclusive and overlap**.

The fixture contains seven complete games and 27 partial recordings, one passed
deal and one empty slot: **291 plays, 97 perspective decisions**. There are 62
numerically eligible decisions (25 Grand defender, 9 Grand declarer, 20 Hearts
defender, 8 Hearts declarer), 33 forced, one unsupported Null and one missing hand.
This is substantial mixed coverage, not a simulation of 360 decisions.

The generated Workspace is 119,302 bytes, SHA-256
`a16fc08d9c5509f7bd275a3338756ba59a88de30a6792ccb27317a41a9586b5f`.

### End-to-end measurement

One fresh recorded-perspective Quick run completed all 62 eligible decisions,
reused zero originals and skipped the other 35 recorded decisions as described
above. The retained Results contain 1,550 completed common worlds, 184,100 card
transitions and 7,750 terminal evaluations. Thirteen decisions have multiple
equally best cards. The 63 immutable objects (one source plus 62 executions)
occupy 119,393,270 bytes; the largest is 2,254,335 bytes. Including manifest
and coordination file, the archive occupies 119,461,546 bytes. This exceeds
the 16 MiB **delivery receipt** byte bound despite staying below 64 objects.
Every overview and detail observation used strict validation of the real archive.

| Operation | Wall seconds | Full admissions | Rollout decodes | Object reads | Object bytes read |
| --- | ---: | ---: | ---: | ---: | ---: |
| Explicit fresh Start to worker exit | 2,029.637 | 1 (initially empty) | 62 | 2,138 | 3,911,618,991 |
| Reopen numerical overview | 224.084 | 2 | 124 | 189 | 358,179,810 |
| Open an original detail | 311.749 | 3 | 186 | 191 | 359,902,142 |

The Start timer excludes fixture creation and opening the Match. The real
producer made exactly 62 Application calls (33.294 s inclusive), including 62
evaluations (17.463 s). Building the 62 strict capture candidates took 115.130 s,
including 62 decoder round trips (62.952 s). Structural manifest update
validation took 1,685.280 s, including reads of existing objects. The two GETs
made **zero** Application/evaluator calls. Their admissions included 95.054 s
and 162.964 s respectively decoding retained rollouts. Timers nest; do not add
the phase times or interpret the 5-second evaluator limit as an HTTP deadline.
Focused tests were running on the same development machine for part of the probe.

This first measurement used a 5,811-byte progress file, before the final
checkpoint digest, file-replacement fencing and publication-lock correction.
The measurement exposed a responsiveness problem: holding the application
and Match locks across structural archive validation would delay progress and
Cancel on larger archives. The private manifest writer now accepts an optional
publication context only around the final compare-and-replace. The worker never
waits for Product locks while holding the store lock; a busy final publication
leaves a save-only candidate. All other writers retain their default context.
A real-execution regression pauses archive validation and verifies both that
Cancel can run immediately and that an intervening source correction prevents
publication. This removes the blocking of unrelated controls; it does not make
archive reads, schema validation or normal commits faster.

The final verification used an independent copy of that above-limit archive,
with one evidence entry and its envelope removed from the manifest's indexed
closure on the copy. The immutable files and original archive were kept. An
initial fixture setup removed only the entry; the strict closure check correctly
rejected that setup before any review. With the valid 61-result starting point,
the complete Quick job **reused 61, computed 1** (one real Application invocation,
one evaluator call) and still skipped the same 35 decisions. The final 63 indexed
objects occupy 119,393,270 bytes, with a 5,839-byte checkpoint. This separately
verifies the final publication path; it is not a claim of 62 new simulations.

| Final operation | Wall seconds | Full admissions | Rollout decodes | Object reads | Object bytes read |
| --- | ---: | ---: | ---: | ---: | ---: |
| Start, reconcile 61 originals, evaluate and save one | 253.129 | 2 | 123 | 251 | 473,848,925 |
| Reopen overview | 206.833 | 2 | 124 | 189 | 358,179,810 |
| Open original detail | 269.429 | 3 | 186 | 191 | 359,902,142 |

The single evaluation took 0.160 s within 0.295 s of Application execution;
the capture candidate took 1.398 s, and the one manifest validation took
39.132 s outside the Product locks. Both passive GETs made zero executor calls.
Independent strict final admission (including above the receipt limit) is a
concrete remaining cost. Full observations are in `volume/measurement.json`,
`volume/counts.json` and `reconcile-final/measurement.json` under the external
evidence directory below.

### Native source browser

The checked source-browser scenario used a smaller, independently disposable
partial Match to exercise the native interaction rather than repeat the volume
measurement. Edge 158.0.4370.33, 1280 × 900, disabled page JavaScript: one
Application/evaluator call before Cancel, process 37368 exited, and reopening in
process 30404 made zero calls. Explicit Resume made four more calls. The original
first reference survived. Both languages, detail and overview return left the
counts at four. The screenshots in `%TEMP%/opencode/332/browser4/overview-de.png`
and `overview-en.png` were visually inspected. The cards and both success counts
align across six columns, without clipped text or horizontal page overflow.
Play 15 shows both sides at 25/25 and the deciding final margin totals
1284/25 versus 1386/25; play 17 is a rule-only row without a simulated value.
These are source observations, not installed acceptance.

After the publication-lock correction, the same native scenario (`browser-final`)
also exercised a cancellation *inside* the evaluator: decision 3 retained a genuine
23/25 cancelled attempt rather than a completed comparison. Restart from process
10900 to 25972 made zero calls before Resume. Resume explicitly retried that
incomplete decision and evaluated the four remaining eligible decisions (five
calls total); it did not evaluate the forced play. Reading both languages and
the saved detail left those counts unchanged. The five complete originals and
the separate cancelled original were present. Both final screenshots were
inspected; the values and six-column alignment matched the first browser run.

### Local validation commands

Development Windows CPython 3.13.7; tool timeout 7,200,000 ms. External temporary
files, logs and JUnit under `$E`. The complete affected selection follows the
existing Match producer/retention consumers, native navigation/feedback, language
and packaging assertions. The additional archive selection covers the changed
private manifest writer and its direct producer, bulk-read, delivery and
maintenance consumers. Store limits, execution codecs and saved-detail
contracts remain unchanged.

```powershell
$E = "$env:TEMP/opencode/332"
$py = "$env:LOCALAPPDATA/Programs/Python/Python313/python.exe"
$env:PYTHONDONTWRITEBYTECODE = '1'
$flags = @('-q','-n','2','--dist=loadfile','--max-worker-restart=0','-p','no:cacheprovider')
$jobs = @('tests/test_whole_match_job.py','tests/test_whole_match_web.py')
& $py -m pytest @jobs @flags --basetemp="$E/focused" --junitxml="$E/focused.xml" --log-file="$E/focused.log" --tb=short
& $py -m pytest @jobs @flags --basetemp="$E/fixed" --junitxml="$E/fixed.xml" --log-file="$E/fixed.log" --tb=short
& $py scripts/verify_whole_match_review.py --output "$E/volume" --measure
& $py scripts/verify_whole_match_browser.py --output "$E/browser4" --browser "${env:ProgramFiles(x86)}/Microsoft/Edge/Application/msedge.exe"
$M = @('match_decision_review_preparation','match_decision_analysis','match_rollout_review',
  'match_rollout_web','match_rollout_retention','automatic_match_rollout_evidence',
  'saved_match_rollouts_web','match_evidence_retention','saved_match_analyses_web',
  'analysis_controls','forced_card_guidance','recorded_review_navigation',
  'rollout_result_presentation','match_game_navigation_web','frontend_language_switching',
  'language_switch_context','language_view_continuity','task_first_language_preservation',
  'frontend_validation_preservation','frontend_localization_foundation',
  'complete_frontend_localization','direct_match_evidence','guided_frontend_packaging',
  'packaging_and_distribution','unified_local_app_web') | ForEach-Object {"tests/test_$_.py"}
& $py -m pytest @M @flags --basetemp="$E/affected" --junitxml="$E/affected.xml" --log-file="$E/affected.log" --tb=short
$J = @('whole_match_job','whole_match_web','frontend_localization_foundation',
  'packaging_and_distribution','unified_local_app_web') | ForEach-Object {"tests/test_$_.py"}
& $py -m pytest @J @flags --basetemp="$E/jobs-final" --junitxml="$E/jobs-final.xml" --log-file="$E/jobs-final.log" --tb=short
& $py -m pytest tests/test_cli_internal_architecture.py tests/test_skatmind_rename.py @flags --basetemp="$E/guards" --junitxml="$E/guards.xml" --log-file="$E/guards.log" --tb=short
# Only after the parallel workers exit:
& $py -m pytest tests/test_match_analysis_action_placement.py -q -p no:cacheprovider --basetemp="$E/exclusive" --junitxml="$E/exclusive.xml" --log-file="$E/exclusive.log" --tb=short
& $py -m pytest @jobs tests/test_frontend_localization_foundation.py @flags --basetemp="$E/receipts" --junitxml="$E/receipts.xml" --log-file="$E/receipts.log" --tb=short
& $py -m pytest @jobs tests/test_app_cli.py tests/test_unified_local_app_contracts.py @flags --basetemp="$E/source-final" --junitxml="$E/source-final.xml" --log-file="$E/source-final.log" --tb=short
& $py -m pytest tests/test_whole_match_job.py -k 'archive_validation or save_boundary' @flags --basetemp="$E/commit-focus" --junitxml="$E/commit-focus.xml" --log-file="$E/commit-focus.log" --tb=short
$A = @('whole_match_job','whole_match_web','automatic_learning_store',
  'automatic_learning_managed_service','automatic_learning_lifecycle','automatic_learning_bulk_read',
  'automatic_learning_delivery_receipt','automatic_learning_maintenance_readability',
  'automatic_learning_source_release','automatic_learning_language_work','automatic_learning_entry_language',
  'automatic_learning_ui','automatic_learning_ui_evidence','learning_landing_delivery',
  'automatic_match_learning','automatic_match_learning_evidence','automatic_historical_learning',
  'automatic_historical_lifecycle','automatic_historical_web','automatic_historical_admission',
  'automatic_session_lifecycle','automatic_session_learning','automatic_session_web',
  'automatic_session_review_corrections','automatic_session_review_corrections_web',
  'match_evidence_retention','match_rollout_retention','session_evidence_retention',
  'saved_match_analyses_web','saved_match_rollouts_web') | ForEach-Object {"tests/test_$_.py"}
& $py -m pytest @A @flags --basetemp="$E/archive" --junitxml="$E/archive.xml" --log-file="$E/archive.log" --tb=short
& $py scripts/verify_whole_match_review.py --output "$E/reconcile" --measure --retained-from "$E/volume"
& $py scripts/verify_whole_match_review.py --output "$E/reconcile-final" --measure --retained-from "$E/volume"
& $py scripts/verify_whole_match_browser.py --output "$E/browser-final" --browser "${env:ProgramFiles(x86)}/Microsoft/Edge/Application/msedge.exe"
& $py -m pytest tests/test_cli_internal_architecture.py tests/test_skatmind_rename.py @flags --basetemp="$E/final-guards" --junitxml="$E/final-guards.xml" --log-file="$E/final-guards.log" --tb=short
$env:RUFF_CACHE_DIR = "$E/ruff"
function python { & "$env:LOCALAPPDATA/Programs/Python/Python313/python.exe" @args }
.\scripts\check.ps1 -Mode Quick -LogDirectory "$E/quick"
git diff --check
git ls-files --others --exclude-standard | ForEach-Object { git diff --no-index --check -- NUL $_ }
```

The first focused run had six passes and three failures. A successful manifest
commit already consumes its candidate; the worker now handles that release
correctly. The cancellation fixture expected two sampled worlds from the older
custom action rather than the ordinary Quick preset's 25. The corrected run
passed nine tests in 67.43 s. Later tests also exercise a real evaluator timeout,
same-content file replacement, second-decision save failure, cross-owner conflict
and damaged progress. Earlier browser probes corrected a DOM readiness predicate,
isolated the source server's counters, and fixed an overflow assertion that
incorrectly counted the vertical scrollbar as a failure.

The 25 complete affected modules (`affected.xml`) passed **678 tests in
1,130.26 s**. The final five-module selection (`jobs-final.xml`) passed **89
tests in 112.01 s**: 15 new job/native cases and 74 overlapping checks. The
overlaps are not additional distinct cases.

The architecture/rename pair passed 67 tests in 10.52 s. The isolated Match
action-placement module passed 25 tests in 77.44 s. After improving the
computed/reused receipt and completed-original preference, the complete
job/native/catalog modules passed 37 tests in 112.34 s. The startup consumers
are included with the final file-identity and stale-checkpoint checks (79 passed
in 112.12 s). The lock-scope/save-boundary selection passed four tests in 35.04 s.
The 30 complete archive and job modules passed 635 tests in 2,276.71 s;
four existing symlink cases skipped on this Windows account. Across the complete
module selections there were **1,343 distinct passing cases and four skips in
56 modules**. Repeated focus/guard runs do not add distinct coverage. No routine
local Full was run. Quick covers Ruff, packaged schema parity and input examples;
it does not certify the distribution matrix or complete regression suite.

### Installed handoff

After hosted acceptance, use the generated import in a disposable installed
home. No manual deal entry or personal Match data is needed:

1. Import the Workspace, open its whole-Match review and choose Quick. With
   complete settlement selected, enter 0 in one offered matador field. Check
   the field error, retained Quick choice and language change. Correct the
   value, select played-game goal and Start without opening Technical settings.
   Inspect progress, then Cancel after initial work.
2. Restart and reopen that Match. Confirm that viewing leaves progress stopped.
   Explicitly Resume, then inspect per-game comparisons and rule-only/gap rows.
3. Compare successes, samples and percentages for played and best cards.
   Open an original result, inspect both downloads and return to the overview.
   Check the same source and decision in German and English.

#332 stays open for automatic partial branch feedback, published-source review,
maintainer integration, automatic exact-commit main `check` and
`v1-supported-platform-matrix`, then this narrow installed check. #208 stays open.
No manual Actions dispatch or release authorization follows from local evidence.

## Published-source correction verification

Starting branch `feat/332-whole-match-review`, clean at
`69ba63330f969fb677d22accae755f874347f65c`. Three native HTTP regression checks
failed as expected before the correction (15.24 s): the rejection returned to
the Match landing instead of the Start form, the required seed had no containing
disclosure, and the completed German comparison omitted the percentage. The
initial corrected web module passed four tests in 30.35 s. Expanded job/web
verification passed 24 tests in 109.76 s before the final coverage additions.

Native HTTP tests also correct only the invalid field and verify the resulting
checkpoint: Quick, complete settlement, explicit seed 19, both analysis inputs
for game 2, and a separately retained bid for game 5. Only the eligible decision
executes. Separate cases cover an omitted seed, invalid effort and seed, file
replacement with identical bytes, same-revision source correction and a
superseded retry. The existing job tests exercise restart, frozen settings,
save-only retry and compatible retained-result reuse. A genuine tied-best
group, a forced play, Null and a retained timeout exercise the distinct display
paths. The validation messages and simulation-success formatter use existing
catalog entries.

The 16 complete affected modules passed **495 tests in 295.36 s**, with no
skips or worker restarts. The separate `origin` invocation rechecks the
native form also served at the direct overview URL before a job exists.

The small source-browser probe used development CPython 3.13.7 and headless
Edge 158.0.4370.33 at 1280 × 900, with page JavaScript disabled. Submitting
Quick, complete settlement, bid 24 and matadors 0 reopened the assumptions at
the invalid field. A native refresh and both language switches preserved the
values and displayed the localized Suit range (1–11). There were zero Application
or evaluator calls, no checkpoint or archive, and unchanged recording bytes.
An explicit language change saves the language preference separately.

The subsequent corrected Start used the explicitly selected played-game goal
with seed 0. Cancel retained one original. Reopening in a new server process
made zero calls before explicit Resume; Resume made four calls for the remaining
eligible decisions. The inspected overview screenshots show Clubs Seven at
21 of 25 (84%) and Clubs King at 22 of 25 (88%) in separate aligned cells.
Play 15 shows both 100% values and the deciding margins 1284/25 and 1386/25;
the rule-only play has no percentage. Both locales fit without horizontal page
overflow. The original-detail round trip added no calls. This is disposable
source-browser evidence, not installed acceptance or a new archive timing run.

### Correction commands

All invocations use a 7,200,000-ms timeout. `$E` is an external evidence
directory; the suffix names below identify the actual pytest temp, JUnit and
log outputs. Tests use no repository-local pytest cache.

The `origin` recheck passed 47 tests in 160.67 s. After parallel workers
exited, the exclusive action-placement module passed 25 in 80.11 s. The final
complete rename and CLI architecture guards passed 67 in 7.09 s. Across the
complete selections this is **587 distinct passing tests**, excluding repeated
checks. Explicit Quick passed (exit 0, 5.180 s): Ruff 0.237 s, packaged schema
parity 0.235 s, input examples 3.814 s. No local Full or installed check was
run. Only this documentation receipt was added after Quick.

```powershell
$E = "$env:TEMP/opencode/332-review-fix"
$py = "$env:LOCALAPPDATA/Programs/Python/Python313/python.exe"
$env:PYTHONDONTWRITEBYTECODE = '1'
$flags = @('-q','-n','2','--dist=loadfile','--max-worker-restart=0','-p','no:cacheprovider')
function outputs($name) {
    @("--basetemp=$E/$name","--junitxml=$E/$name.xml","--log-file=$E/$name.log",'--tb=short')
}
$o = outputs red
& $py -m pytest tests/test_whole_match_web.py -k 'invalid_start or seed_is_optional or native_controls' @flags @o
$o = outputs green
& $py -m pytest tests/test_whole_match_web.py @flags @o
$o = outputs fencing
& $py -m pytest tests/test_whole_match_web.py tests/test_whole_match_job.py @flags @o
& $py scripts/verify_whole_match_browser.py --output "$E/browser" --browser "${env:ProgramFiles(x86)}/Microsoft/Edge/Application/msedge.exe"
$M = @('whole_match_web','whole_match_job','frontend_validation_preservation',
  'frontend_language_switching','language_switch_context','task_first_language_preservation',
  'language_view_continuity','operation_feedback_language','frontend_localization_foundation',
  'complete_frontend_localization','rollout_result_presentation','match_rollout_web',
  'unified_local_app_web','completed_trick_input_grouping','learning_report_attachment',
  'packaging_and_distribution') | ForEach-Object {"tests/test_$_.py"}
$o = outputs affected
& $py -m pytest @M @flags @o
$o = outputs origin
& $py -m pytest tests/test_whole_match_web.py tests/test_language_switch_context.py @flags @o
# After the parallel workers exit:
$o = outputs exclusive
& $py -m pytest tests/test_match_analysis_action_placement.py -q -p no:cacheprovider @o
$o = outputs guards
& $py -m pytest tests/test_skatmind_rename.py tests/test_cli_internal_architecture.py @flags @o
$env:RUFF_CACHE_DIR = "$E/ruff"
function python { & "$env:LOCALAPPDATA/Programs/Python/Python313/python.exe" @args }
.\scripts\check.ps1 -Mode Quick -LogDirectory "$E/quick"
git diff --check
git ls-files --others --exclude-standard | ForEach-Object { git diff --no-index --check -- NUL $_ }
```

## Delayed Cancel and Resume redirects

On reviewed commit `b9ec5feb26528d8a64b0710d4a2a329d97f9741f`, two
authenticated native HTTP regressions failed in 8.08 s. Each holds an accepted
control immediately before redirect, waits for its worker to finish or pause,
then submits Quick with `matadors_2=0` on the current form. The new Start
returned 400 with feedback generation 1. Releasing the older 303 removed that
exact generation in both cases. The Resume fixture has a genuine decision
missing matadors under complete settlement; the Cancel fixture keeps its worker
alive until the actual stop event. Neither needs timing sleeps.

With feedback cleanup inside control acceptance, the same two tests passed in
19.02 s on development CPython 3.13.7. They check the retained generation,
source binding, Quick selection, invalid value and localized field error on
refresh and EN → DE → EN navigation. A stale submission returns 409. Correcting
only the matador field starts the Quick review and produces a computed original;
replaying the consumed retry or old control returns 409. The complete
`test_whole_match_web`, `test_whole_match_job`, `test_frontend_validation_preservation`
and `test_language_switch_context` modules passed 96 tests in 290.79 s.

#333 adds a [numbered-game scope and passive progress display](match_game_navigation.md#task-and-analysis-scope-amendment-333)
over the same worker, options and retained originals. Existing version-1
checkpoints continue as whole-Match runs.
