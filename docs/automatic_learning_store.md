# Automatic Learning private store (Issue #309, S1)

## Archive compatibility across package versions (Issue #374)

The private compatibility policy is in `automatic_learning_compatibility.py`.
Storage, reading and publishing answer separate questions. The original
storage format still preserves opaque evidence, including unsupported data.
An intact object or a successful structural storage operation alone never
authorizes consumption. A typed publisher must pass the same semantic
readers used for restart. No archive migration is performed.

### Reading and writing

The only registered production package is `0.17.0`. Readers use exact
archived contracts independently of the running distribution. A writer must
have matching distribution, module and package versions, a complete writer
and reader table, and an authorized source/execution combination. Missing
metadata (`0+unknown`), conflicting providers, unlisted versions and
unregistered local version suffixes grant no write authority. There is no
version-range inference or runtime override. Private tests register a second
writer only in isolated test processes.

The outer object, payload and producer contracts are version `1` where
present. Headers require the exact fields `version`, `producer`,
`producer_contract` and `package_version`, with integer versions. The existing
per-kind readers also enforce original bindings, exact field sets and method
semantics. The following table lists the active private object codecs:

| Kind | Codec | Producer |
|---|---:|---|
| Match source and ordinary decision | 2 | `managed_match_decision` |
| Match rollout | 2 | `managed_match_rollout` |
| Session source, decision and rollout | 2 | `managed_session_recorded_review` |
| Historical source, saved Review and Match Historical | 2 | `native_historical_review` |
| Session auction | 2 | `original_ten_auction_rollout_v1` |
| Match auction, personal list points | 5 | `original_ten_auction_rollout_v1` |
| Match auction, conditional `tournament_net` | 6 | `original_ten_auction_rollout_v1` |
| Session and Match pickup | 2 | `joint_pickup_rollout_v1` |

Legacy comparison payloads contain only Request and Result. Their execution
package is unknown. The reader accepts them with the compatible original
`0.17.0` source and leaves them headerless. Session auction and both pickup
families retain codec `1`. Match auction `1` retains conditional settlement;
`2` through `4` retain their specific score reconstruction rules for points.
New `5` uses the current points rules and `6` uses current conditional
settlement. Comparison exports still serialize just the canonical Request or
Result. Existing Match Strategy-source downloads retain their original bytes.

### Original ownership, coverage and publication

Live Match and Session records are resumed in full. An indexed source version
must decode under its own producer, agree with the live document and projection,
and exactly reproduce its canonical bytes and record including scope, revision
and reference. Only the package label of the temporary comparison projection
comes from the validated original. The actual original supplies downstream
dependencies. A changed content fingerprint produces a distinct version even
at equal revision. Conflicting, missing or unsupported originals cannot be
silently replaced. Historical source and execution reconstruction both use
the source package; normalized source options and the exact executed draft
remain separate. Standalone manual Reviews remain ineligible for Learning.

A genuine new execution carries its own writer header, including when its
original source came from another authorized package. Identical retries keep
the exact execution ID. Multiple reports on one Session Play count once for
covered decisions, keyed by source version and observed Play revision.
Match preparation retains its existing Teacher joins, consensus, completeness
and distinct-situation rules. Explicit opt-outs, corrections, deletion,
ambiguous ownership and time-sensitive financial eligibility retain their
existing effects.

All store mutations check writer authority, including initialization,
reservation, object publication, manifest changes and cleanup. Comparison
and batch workers check required retention before new analysis. Exact
admitted comparison reuse can remain read-only. Optional direct analysis
can still show a local result when retention is unavailable. Ordinary
recording does not depend on archive authorization.

For direct Session and Match saves, including save-only retries, the opened
file identity must still match. The bounded family inventory must resolve the
exact path to one unambiguous owner of that version. Each attempt captures
that inventory before storage initialization and rechecks its membership,
physical identities and bytes under the recording publication barrier before
reservation and at manifest publication. A duplicate owner or byte-identical
file replacement invalidates the attempt. A fresh open can establish a new
binding once ownership is unique. Existing authorized archive downloads do
not require the live recording. A late conflict can leave unindexed objects
for explicit maintenance.

Session and whole-Match reviews can reuse exact admitted comparisons in a
read-only runtime. When new work requires publication, the worker preserves
progress in the existing paused state. Setup, progress and overview explain
the current writer restriction in the selected language. A blocked Resume
does not launch another worker. Reopening with a compatible writer allows
explicit continuation, subject to the usual file and financial checks.

An authorized writer can also be blocked for one exact recording. The
application distinguishes an unsupported archived original from a readable
original that cannot be paired with a new execution from this version.
Neither restriction changes the writer's authority over other recordings.
Direct Session, Match and Historical analyses keep their local results and
explain why new evidence cannot be saved. Auction and pickup comparisons
check for exact admitted reuse before requiring a new execution.

Setup, settled progress and controls distinguish the write restriction from
the opportunity to reuse results. An unreadable indexed original blocks
Resume even for a finished run. If that original becomes readable, explicit
Resume can adopt complete comparisons for the frozen decisions, settings
and financial context while the source and current writer are still an
unsupported pair. Valid references keep their identities. Partial recovery
leaves the remaining gaps paused until new work is authorized. A fully
readable run can be reconciled again. A blocked Resume or equivalent Start
preserves the receipt and starts no worker, including across restart.

Active status polling does not inspect the archive. Settled diagnostics
check the bounded manifest and exact original. Under a write restriction
they can inspect matching indexed reports for the run, without a store
snapshot, archive-wide admission or cross-request cache. This is advisory.
Explicit continuation checks typed evidence again, and the worker and
result delivery retain their independent admission and authority checks.
Viewing or switching languages never adopts results. Storage errors and
damaged objects retain their separate recovery paths.

Typed evidence publication validates the source, execution and single exact
dependency before reservation, then binds the writer and before/after manifest
fingerprints to that attempt. Update checks the still-selected prior inputs,
pins retained dependencies, verifies new sources and admits the proposed
descriptor before publication. A compatibility failure affecting even one
previously selected live dependency prevents replacement of the generation.
An individual missing or corrupt object has a different outcome. An explicit
update can prepare the remaining verified inputs, recording `missing` or
`corrupt` for affected reports and `dependency_unavailable` for reports
whose original is damaged. The previous descriptor and indexed originals
are retained. Damage does not override an independent compatibility refusal.
An invalid manifest blocks the entire update. Generation codec `1` stays
structural only; `2` through `6` retain their semantic adapters. Codec `6`
selects the points adapter for Match auction `2` through `5`.

Installation checks the committed descriptor and available dependencies again.
Existing owner, byte, inventory, accounting and final-response checks still
apply on receipt hits and strict fallback. Passive viewing never runs a new
analysis or rewrites history. After restart, use the explicit update action
to reconstruct a saved review. A compatibility refusal, a failed save and a
committed review awaiting reconstruction have separate feedback. Preserve
unsupported archives and orphans for separately authorized recovery. A real
package change requires new compatibility decisions and installed upgrade
verification; no downgrade guarantee follows from these tests.

## Earlier storage and adapter milestones

Current follow-up: the maintainer identifies #309, its strict-resume correction
and installed service acceptance as complete at the #310 starting baseline.
Historical pending-status records below remain point-in-time records. Issue #310
adds only the [S2 ordinary Match adapters, capture, access and retry](ordinary_match_analysis_retention.md)
on this unchanged storage format. Its typed object codecs use version `2`;
S1 opaque codec-1 fixtures remain non-consumable. The S1 service descriptions below
describe the original foundation; the linked S2 document is authoritative for the
new `read_evidence` admission and optional final commit guard.

Separate S3 follow-up: [Issue #311 rollout retention](match_rollout_analysis_retention.md)
adds explicit `rollout`/`match_rollout` admission. Both Match families deliberately
reuse the original codec-2 `match_source` bytes/header and one SourceVersion record.
Store format, S1 opaque behavior, quotas and transaction lifetime remain unchanged.
The historical S1/S2 descriptions and validation records below are preserved.

Separate S4 follow-up: [Issue #312](automatic_match_learning_s4_verification.md)
adds a distinct preparation reservation owner and **generation object codec 2**
with an exact input ledger and strict service-level semantic recipe admission.
Manifest/storage envelope version `1`, S2/S3 source/evidence bytes, existing quotas,
pins and cleanup semantics remain intact. Codec-1 generation descriptors remain
storage-only. Current/previous replacement is one manifest CAS; derived artifacts
stay process-local and restart reconstruction is explicit.

Separate S6 follow-up: [Issue #314](automatic_session_learning_s6_verification.md)
registers native Session source/ordinary/rollout object codec **2** and an explicit
mixed generation codec **3**. Original complete Session fingerprints, native public
execution tuples and genuinely captured internal provenance are reconciled on
admission. Codec-2 Match generation admission and S2/S3 bytes remain unchanged.
The one bounded delivery receipt additionally binds fresh mixed source membership;
source-history release retains existing reference-first and reader protection.
Manifest/storage envelope version **1** and all existing quotas remain intact.

S7 follow-up: [Issue #316](automatic_historical_learning_s7_verification.md) registers
codec-2 `historical_source`, `historical_review` and `match_historical` objects and
explicit generation codec **4**. Optional manifest `historical_heads` binds each
live manual source to one exact successful execution; `historical_retired` prevents
save-only retry from reviving a deleted identity. Empty fields are omitted so legacy
manifest bytes remain exact. Source, execution and head publish in one manifest CAS.
Cleanup cannot release live-head dependencies. The Match continuity basis survives
Historical-only descriptor retirement.

Historical native tuples use private lossless `zlib-json-v1` encoding with strict
length, digest, complete-stream and trailing-data checks. Each expanded tuple is
bounded at 128 MiB; the existing stored-object 16-MiB and total 512-MiB quotas remain
unchanged. The optional exact-byte delivery receipt can retain admitted typed values
only within its existing 64-object/candidate and 16-MiB stored-byte bounds, plus a
128-MiB expanded-native bound. Every hit still reads exact current bytes and inventory;
larger values take strict admission. No TTL or metadata-only authority is introduced.
Standalone strict `read_evidence` and mutation admission retain their boundaries.

## Cent comparisons (Issue #370)

Automatic Learning checks each retained comparison against its own recorded
game. Confirming a result, opening another game, correcting another result,
finishing a round or starting the next one preserves a comparison when that
game's binding and financial terms still match. A form or result already open
during a change to its round can expire. Return to automatic Learning and use
**Update Learning review** to check the saved state again.

* Original admission still verifies the exact saved recording, decision,
  observation, cutoff, method, settings, Request and Result. For an auction or
  pickup/discard comparison, Learning resolves the saved round revision,
  context fingerprint and game position in verified accounting history. It
  compares that game's binding and terms with the current ones. A later round
  revision or a new binding for another game alone does not disqualify it.
* For a recorded personal-return rollout, Learning compares the original
  `RecordedCentContext` directly with the current game. Both checks require a
  unique matching Session version, physical membership receipt or verified
  legacy prefix, participant mapping, seat order, perspective, round, position,
  tariff, platform and accounting rule. A fee flag alone cannot establish
  platform identity. Unverifiable terms cannot qualify a financial comparison.
  Ordinary card decisions and nonmonetary rollouts need no accounting lookup.
* An incompatible comparison hides the affected installed review, including a
  retained previous review. Explicit Update selects the remaining compatible
  executions. Restoring the original terms can qualify an execution again on
  Update. Source and analysis exclusions still apply. Two eligible executions
  of one play count as two executions and one covered decision. Eligibility
  changes neither reprice the saved originals nor make them cleanup candidates.
  Saved analysis downloads retain their independent checks.

The inventory uses typed values from the same strict archive admission or its
verified bounded receipt. Changed journal bytes require fresh resolution of
the watched rounds. Independent tables can change without expiring a view.
Per-Session write epochs also detect a change followed by restoration during
an operation. A cooperating accounting writer takes a separate per-home lock
last, across journal replacement and notification of all affected Sessions.
Learning uses that lock for the final watched-epoch comparison and for the
final manifest check and replacement. The comparison can re-enter it during
publication. This avoids waiting under the archive lock for the general home
lock, which a Session evidence producer can hold while entering the archive.
Unrelated writes leave the watched epochs unchanged.

The locked comparison authorizes installation, reuse or consumption at that
point. HTTP delivery checks again after independent validation before headers,
including a final check before publishing Update feedback. A later write cannot
recall an authorized response. Preparation, archive reconstruction, rendering
and transmission hold no accounting lock. A confirmed publication that loses
freshness before installation still requires explicit recovery. No generation
format or original bytes change.

## Recording inventory preparation (Issue #367)

Each live inventory passes the strictly decoded candidate through one strict
resume and immediately builds the source from that exact document. A Match
Snapshot uses that same resume; a Session still projects saved coverage with
its own accepted State replay. Independently supplied documents retain the
standalone source and Snapshot verification paths. No new receipt or cache
is involved. Duplicate detection, exclusions, unsupported versions, historical
reconciliation and physical inventory checks still cover the entire input.

On a synthetic 30-Play Session with ten Checkpoints, archive-free `/learning`
still performed seven physical reads across initial capture, independent
final authorization and membership checks. Strict recording reconstructions
fell from four to two, with two separate coverage calls. Historical prefix
reconstruction remains necessary for both resume and coverage. The existing
bounded receipt for retained evidence and its complete strict fallback above
capacity are unchanged. These development counts describe work on that
fixture; filesystem costs and elapsed times vary.

## Retention, selection and explicit updates (Issue #365)

Match, Session and manual Review saves stage against a strictly parsed manifest.
Each producer still validates the original execution, reserves space, checks
dependencies and occupied objects, and publishes immutable objects before the
guarded manifest CAS. Pickup and auction reuse project matching originals from
one strict admission. Interrupted saves still use fresh recovery evidence.
Publication validates the entire proposed manifest and its closed graph. It
reads and validates each new or changed reference and every transitive dependency,
including already indexed sources. An unchanged, unrelated quarantined entry
does not block a new publication. This check grants no evidence access.

An analysis selection POST admits the signed original once. Changing only
exclusions requires no second object traversal. Direct and batch origin checks
still cover physical recording identity, nonblocking acquisition and the final
manifest check through replacement. No POST authority crosses the redirect.

Saved and batch detail HTML and direct Session decision pages can retain the
exact wire bytes decoded during their own initial strict snapshot. This
response-local receipt holds no typed executions. Only a complete, healthy,
bounded admission qualifies. Final authorization consumes the receipt once:
it freshly reads the manifest and every indexed file, compares bytes and
inventory, checks owner and limits and rechecks the manifest. Ineligible or
changed inputs require strict admission or rejection. Original downloads and
lists keep both strict admissions; reader lifetime and origin checks are
unchanged. Direct Match feedback retains its separate byte-bracketed receipt.

The explicit automatic update POST shares inspection within the response.
Before preparing, it checks the form's owner, attempt, installation, inventory,
epoch and archive against the fresh update capture. Preparation keeps its own
ordered strict bulk admission, pins and candidate reservations. After the
unlocked build, an exact bounded receipt can avoid repeated typed reconstruction
only after fresh byte and inventory verification. Installation captures the
committed archive independently of live inventory. A newer manifest takes
precedence. If the guarded live freshness check fails after confirmation,
the generation remains committed and needs explicit reconstruction. Installation
does not retry or publish a bundle on that failure. For a changed archive,
only its bounded admission can pass to the next capture, which rereads the
bytes and builds fresh mixed inventory. A reconstructed or reused generation
still requires independent authority. Generation pins
during consumption check the same complete closure as result delivery.
The result view, redirect headers and subsequent GET remain separate checks.

The limits remain 64 objects, 16 MiB stored and 128 MiB expanded, with live
candidates included in the mixed input bounds. An exact hit on previously
bounded immutable bytes needs no second expansion calculation. New automatic
receipts retain the two outer reads and indexed-byte checks described below.
No new persisted data, cross-request cache, timing threshold, analysis or
automatic preparation is introduced. Deterministic work and interference
cases are in `tests/test_automatic_learning_publication_work.py` and the
existing delivery, bulk-read and selection modules.

## Automatic result delivery (Issue #364)

The Learning landing page, automatic entry, result, detail and download GETs share
one response-local operation. Capture or token resolution checks the archive and
live sources. Reader entry and language validation can share that inspection for
the same binding, with process identity and source epoch checks. The binding
includes the exact service store: reopening the same root cannot transfer a view.
Each inspection admits the selected current or retained previous descriptor and
checks dependencies on the same verified immutable object.

Under the existing store guard, the generation reader still checks the manifest,
walks the complete indexed closure and reads every dependency. A matching bounded
receipt from this binding can replace envelope reconstruction only when the owner,
limits, manifest and storage inventory match. Each fresh bounded file must match
both the receipt bytes and the indexed size, terminator and object fingerprint.
Other pins and receipt-ineligible deliveries retain
strict object reads. No receipt is attached to the view or saved on disk.

When seeding a receipt, both reads surrounding strict admission must agree.
Every retained object must also match the indexed length, final LF and `object_v1`
fingerprint verified by that admission. This rejects the same substituted bytes
appearing on both sides of a genuine read, including during final authorization.
The check uses bytes already in memory and runs only on receipt creation.

The reader protects storage lifetime through the body write. Rendering and network
I/O hold no store mutex. Immediately before headers, final authorization bypasses
operation reuse and independently validates the archive and live sources again.
The root is rechecked before installing pins; release only unwinds the original
counters and held lease, even when an owned directory check fails. Cleanup
confirmation stays outside reader acquisition so viewing exact consent does not
change its epoch.

## Operation-scoped bulk reads (Issue #318)

The baseline for this correction is `24e7dfe62b3544cdbb988b25d592083233ba2289`
on `bug/318-learning-bulk-read`, initially clean. Product code changes in the store
and four private frontend consumers. No persistence format, evidence codec, public
contract, download representation or independent collection owner changes.

`read_evidence_many(evidence_ids, expected_manifest=...)` accepts an immutable tuple
of requested identities and the original manifest fingerprint. Under the existing
store coordination lock it checks that manifest and indexed membership, reads the
complete indexed archive through bounded exact-byte/object/dependency validation,
performs **one complete typed semantic admission**, and rechecks the manifest.
It returns only the requested typed values in caller order, including repeated IDs.
Unknown IDs fail as unindexed; missing, corrupt or unsupported requested evidence
raises `UnsupportedEvidenceError` without a partial result. Independently intact
evidence remains readable. An empty selection checks the expected manifest without
loading evidence. `read_evidence` retains its strict single-record behavior through
the same private admission helper.

The tuple is operation-local data, **not a delivery credential**. The store retains
no new receipt, cross-operation cache, TTL or metadata-based authority. Each strict
bulk call reads current bytes again. Existing typed source, original execution and
download reconciliation, owned-root checks and same-size/same-mtime corruption
detection remain active. The complete archive is processed even when only a subset
of IDs is requested; neither receipt overflow nor unavailable unrelated evidence
truncates the index.

Migrated consumers:

* Automatic Learning Update reads its ordered selected evidence once inside its
  existing reader pins. Post-build strict snapshot comparison, reservations,
  source/owner/attempt checks, manifest CAS and installation authorization remain.
* Maintenance previews bulk-load available evidence captions once, preserve the
  original entries and `None` captions for unavailable evidence, and end reader
  pins before capturing the exact cleanup preview/consent epoch. Source-release
  consent, final source checks and reference-first cleanup are unchanged.
* Saved Match and Session analysis lists bulk-load the same available entries in
  manifest order. Final delivery additionally checks that every rendered evidence
  ID remains available, so bytes corrupted after projection cannot deliver stale
  captions under an otherwise unchanged manifest. Original-record routes and
  original Request/Result/Strategy-source downloads keep their contracts.
* Saved Historical Review lists share one load across both source-head and evidence
  captions. The existing bounded delivery receipt, when eligible, is freshly
  byte-checked once for that bulk phase; otherwise the service uses strict bulk
  admission against the binding's manifest. Original binding validation, reader
  pins, final HTTP authorization and stale-response recovery remain in place.

The receipt stays bounded at **64 objects/candidates**, **16 MiB stored bytes** and
**128 MiB expanded native values**. Per-object/expanded-tuple bounds, the **512 MiB**
store quota and **2,048 entries per evidence class** remain unchanged. Above receipt
limits, full strict processing remains available without eviction or omission.
Restart still requires strict admission. Passive list/caption operations perform
zero Card analysis and zero archive mutation; Update derives from existing evidence.
Cooperating reader pins, source barriers and reservations remain separate from these
temporary values. Filesystem checks remain optimistic against uncontrolled writers.

### Work evidence and affected validation

The new complete `tests/test_automatic_learning_bulk_read.py` uses genuine Match
Immediate, genuinely unavailable early Match Search, Session and guided Historical
executions. Counters wrap real archive reads, full admission and successful typed
retained-result loads without replacing their implementation. Fixture creation and
publication are measured separately; retained-result loading is not Card analysis.
Two requested-count comparisons use the unchanged strict single-record path as the
before-work reference on the identical disposable archive:

| Requested records | Complete admissions, before → bulk | Indexed objects/read objects | Retained Results loaded | Object bytes read |
| ---: | ---: | ---: | ---: | ---: |
| 2 | 2 → 1 | 14 → 7 | 8 → 4 | 13,552,006 → 6,776,003 |
| 4 | 4 → 1 | 28 → 7 | 16 → 4 | 27,104,012 → 6,776,003 |

The focused serial observation was **8.527 → 4.386 seconds** for two requested
records and **21.226 → 5.253 seconds** for four. These are bounded local observations,
not latency gates, full-tournament measurements or measured CI speedup. This fixture
created three new Card executions in 5.491 seconds plus one separately scoped genuine
Historical execution. Each disposable publication/snapshot setup performed five
admissions, 17 indexed-object visits, 39 object reads (47,562,771 bytes), and ten
retained-result loads; setup took 20.336–32.250 seconds in that invocation. Those
setup costs are excluded from the before/after read times above.

Consumer checks use five genuine retained bindings in nine indexed objects, including
two independent guided sources with equal original public Game/Player IDs. Update,
maintenance and Match/Session list bulk phases each admit once and load five retained
Results. An eligible Historical receipt phase performs zero new typed admissions
but still reads all nine exact objects; its overflow phase admits once. Complete
list operations retain their constant boundary work: Match/Session lists performed
three admissions each; the Historical list performed zero with a warm exact receipt
and seven with strict fallback. Source/evidence links, ordering, original download
bytes, maintenance consent and same-metadata corruption rejection are also asserted.
These are behavioral checks accompanied by work counters, not call-count substitutes.

The fallback coverage includes tightened object-count and byte thresholds using the
same genuine four-Report archive, plus a **67-object / 34-Report** archive crossing
the unchanged production 64-object limit. Its additional independent Historical
bindings reuse a genuine captured execution; they do not invent an execution Result.
All requested records must be admitted and retain their original bytes.

Final affected selection consists of these **29 complete modules** under `tests/`:

* Store/shared admission and lifecycle: `test_automatic_learning_bulk_read.py`,
  `test_automatic_learning_store.py`, `test_automatic_learning_lifecycle.py`,
  `test_automatic_learning_delivery_receipt.py`.
* Match preparation, native codecs and producer compatibility:
  `test_automatic_match_learning.py`, `test_automatic_match_learning_evidence.py`,
  `test_automatic_match_evidence.py`, `test_automatic_match_rollout_evidence.py`,
  `test_match_evidence_retention.py`, `test_match_rollout_retention.py`.
* Migrated maintenance and browser lists, original consent/language bindings and
  independent collections: `test_automatic_learning_ui.py`,
  `test_automatic_learning_ui_evidence.py`, `test_automatic_learning_source_release.py`,
  `test_automatic_learning_maintenance_readability.py`,
  `test_automatic_learning_language_work.py`, `test_automatic_learning_entry_language.py`,
  `test_saved_match_analyses_web.py`, `test_saved_match_rollouts_web.py`.
* Native Session admission, saved lists and correction isolation:
  `test_automatic_session_evidence.py`, `test_automatic_session_learning.py`,
  `test_automatic_session_web.py`, `test_automatic_session_review_corrections.py`,
  `test_session_evidence_retention.py`.
* Native Historical admission, saved lists, head/correction/deletion isolation and
  Match Historical compatibility: `test_automatic_historical_admission.py`,
  `test_automatic_historical_evidence.py`, `test_automatic_historical_learning.py`,
  `test_automatic_historical_lifecycle.py`, `test_automatic_historical_web.py`,
  `test_automatic_match_historical_evidence.py`.

This selection follows the five Product-file diff, the shared single-record helper
and its genuine-evidence callers, rather than expanding into CLI, solver or unrelated
transport suites. None belongs to the four exclusive modules in
[the validation policy](faster_validation.md); those modules' assignments are unchanged.
The selected parallel workers must exit before the final explicit Quick invocation.

Development CPython 3.13.7 was used, with a **7,200,000 ms** timeout for every
validation invocation. External evidence lives under
`C:\Users\HENNIN~1\AppData\Local\Temp\opencode\318-*`; no maintainer data or installed
UAT environment is used.

| Invocation | Result | Elapsed |
| --- | --- | ---: |
| Pre-implementation `-k bulk_work` | 2 expected failures: bulk method absent; 6 deselected | 91.71s |
| Initial complete bulk test module | 8 passed | 346.45s |
| Added consumer/content/final-delivery checks | 7 passed, 8 deselected | 1313.07s |
| Final 29 complete affected modules, two file-grouped workers | **613 passed, 4 skipped** | **3722.96s** |
| Final explicit `.\scripts\check.ps1 -Mode Quick` | **Passed, exit 0** | **22.296s** |

The final collection contains **617 distinct tests**, including all **16** new bulk
tests. The four existing skips are actual file/root/source-directory symlink checks
requiring unavailable Windows account privileges; actual junction checks pass.
There were no final pytest failures or warnings. No selected module requires the
exclusive phase; both parallel workers finished before Quick. Focused executions
are repeated coverage, not additional distinct passing tests. The first targeted
Ruff invocation found five line-length findings; those were fixed and the next
targeted Ruff invocation passed before complete-module validation.

The final run reconfirmed the table's deterministic counts exactly. Its concurrent
two-worker timing observations were 8.162 → 4.543 seconds (two requested) and
19.076 → 4.274 seconds (four requested). They are not directly comparable to a CI
run or a controlled serial benchmark. The actual production-limit test admitted
all **34 Reports / 67 objects**, reading **9,531,123 bytes**, with **one** complete
admission and **34** typed retained-result loads. Creating/publishing its 30
additional genuine Historical bindings took **21.659s**, with **zero additional
Card executions**, separately from the measured bulk phase.

Exact commands, with `$E` abbreviating the verified existing external parent and
`$Affected` expanded in the actual invocation order:

```powershell
$E = 'C:\Users\HENNIN~1\AppData\Local\Temp\opencode'
py -3.13 -m pytest tests/test_automatic_learning_bulk_read.py -k bulk_work -q -s -p no:cacheprovider --basetemp "$E\318-red"
py -3.13 -m pytest tests/test_automatic_learning_bulk_read.py -q -s -p no:cacheprovider --basetemp "$E\318-bulk-focused" --junitxml "$E\318-bulk-focused.xml"
py -3.13 -m pytest tests/test_automatic_learning_bulk_read.py -k 'native_lists or mixed_update or list_bulk' -q -s -p no:cacheprovider --basetemp "$E\318-consumers-focused" --junitxml "$E\318-consumers-focused.xml"
$Affected = @(
  'tests/test_automatic_learning_bulk_read.py',
  'tests/test_automatic_learning_store.py',
  'tests/test_automatic_learning_lifecycle.py',
  'tests/test_automatic_learning_delivery_receipt.py',
  'tests/test_automatic_match_learning.py',
  'tests/test_automatic_match_learning_evidence.py',
  'tests/test_automatic_match_evidence.py',
  'tests/test_automatic_match_rollout_evidence.py',
  'tests/test_match_evidence_retention.py',
  'tests/test_match_rollout_retention.py',
  'tests/test_automatic_learning_ui.py',
  'tests/test_automatic_learning_ui_evidence.py',
  'tests/test_automatic_learning_source_release.py',
  'tests/test_automatic_learning_maintenance_readability.py',
  'tests/test_automatic_learning_language_work.py',
  'tests/test_automatic_learning_entry_language.py',
  'tests/test_saved_match_analyses_web.py',
  'tests/test_saved_match_rollouts_web.py',
  'tests/test_automatic_session_evidence.py',
  'tests/test_automatic_session_learning.py',
  'tests/test_automatic_session_web.py',
  'tests/test_automatic_session_review_corrections.py',
  'tests/test_session_evidence_retention.py',
  'tests/test_automatic_historical_admission.py',
  'tests/test_automatic_historical_evidence.py',
  'tests/test_automatic_historical_learning.py',
  'tests/test_automatic_historical_lifecycle.py',
  'tests/test_automatic_historical_web.py',
  'tests/test_automatic_match_historical_evidence.py'
)
py -3.13 -m pytest @Affected -q -n 2 --dist=loadfile --max-worker-restart=0 --durations=20 -p no:cacheprovider --basetemp "$E\318-affected" --junitxml "$E\318-affected.xml" -o junit_logging=all -o junit_log_passing_tests=true
function python { & 'C:\Users\Henning-DT\AppData\Local\Programs\Python\Python313\python.exe' @args }
.\scripts\check.ps1 -Mode Quick
git diff --check
```

Both targeted Ruff invocations used `py -3.13 -m ruff check` with the five changed
Product files and `tests/test_automatic_learning_bulk_read.py`. The complete-module
JUnit file retains captured work/timing output, original skips and per-test times.
Final Quick passed Ruff (0.141s), exact packaged-schema parity (0.067s), and Root/Session
input examples (1.925s). Its logs are in
`C:\Users\Henning-DT\AppData\Local\Temp\skatmind-check-uafexfv1`, with source digest
`86690ec9dcce66a10d059470609a11cc6a0742f6733f1e252724e5e6787507c6`.
Only this documentation verification result was added after Quick; Product/tests
remain those from the successful complete-module run. Quick does not certify
generated outputs, distributions, the installation matrix or complete regression.

Status: **locally validated; exact-commit hosted CI pending**. Starting and ending
HEAD are both `24e7dfe62b3544cdbb988b25d592083233ba2289`; all seven intended files
remain unstaged/uncommitted. The final diff consists of
`src/skatmind/automatic_learning_store.py`,
`src/skatmind/app_web/automatic_match_learning.py`,
`src/skatmind/app_web/automatic_learning_controller.py`,
`src/skatmind/app_web/saved_match_analyses.py`,
`src/skatmind/app_web/saved_historical_reviews.py`,
`tests/test_automatic_learning_bulk_read.py`, and this document.

### Acceptance and concrete limits

This diff specifically affects installed **multi-record Update, maintenance previews,
Saved Match/Session analyses and Saved Historical source/evidence lists**, including
original downloads and stale-list recovery. A narrow maintainer-installed check of
those paths using disposable genuine evidence below/above receipt limits is relevant
after exact-commit hosted gates. It does not reopen unrelated installed CLI parity or
accepted UAT sequences. No UAT build is created, installed or started by the agent.

One complete archive admission per strict bulk phase still costs proportional work
in archive size and loads all retained Results once, including unrequested entries.
Independent publication/final-delivery checks can add further full passes, especially
above receipt limits. This change neither removes that necessary work nor establishes
a full-tournament/CI timing claim. Keep #318 open pending exact-commit hosted
`check` / `v1-supported-platform-matrix` and maintainer acceptance. No Full run,
extra CI measurement run, installed acceptance or release authorization is claimed.

### Issue #318 hosted failure correction

The follow-up started on the existing `bug/318-learning-bulk-read` branch at
`81d31e7f53c54b2fdde058bc6d5de272dbe789c7`, with a clean index/worktree. The earlier
local results above remain historical evidence, not hosted acceptance.

Authenticated read-only retrieval inspected run
[`43489665088`](https://github.com/hnnng-w/skatmind/actions/runs/43489665088), failed
Ubuntu job `132107386935` (including its full log), Windows job `132107386947`, and
final `check` job `132163300694`. Artifact API metadata binds `regression-ubuntu`
**14076027583** and `regression-windows` **14074841685** to that exact run, branch
and HEAD. Their `summary.json` files independently record the same commit and
source digest `577444fdf75ae11559852bce59291e1a0d950a3fe898e6a519229b7641a8211b`.
Both artifacts were available and downloaded without an authentication blocker.
Evidence is retained outside the checkout under
`C:\Users\HENNIN~1\AppData\Local\Temp\opencode\318-hosted-43489665088`.

#### Complete failure inventory and proven cause

There is exactly **one** failed setup/call/teardown record across the two artifacts:

```text
tests/test_automatic_learning_source_release.py::test_shared_evidence_and_independent_manual_copy_keep_original_sources
```

It failed in **call**, on Ubuntu parallel worker `gw1`, CPython 3.13.15. The complete
pytest traceback is in `regression-ubuntu/pytest-parallel.log`, lines 182–247, and
the retrieved job log. Its relevant final frame is:

```text
        confirm(browser, preview)
        remaining = archive.snapshot().manifest
        assert len(remaining.sources) == 2 and len(remaining.evidence) == 2
        assert source.record in remaining.sources
        # Explicit fixture removal of only one Report proves the shared dependency remains protected.
        partial = archive.preview_cleanup(expected_manifest=remaining.fingerprint,
                                          remove_evidence_ids=(shared_reports[0].evidence.identity,))
>       assert archive.commit_cleanup(partial).status == "saved"
E       AssertionError: assert 'conflict' == 'saved'
E         - saved
E         + conflict
tests/test_automatic_learning_source_release.py:340: AssertionError
```

This is a **test synchronization defect involving its real HTTP reader**, not a
timeout or demonstrated Product admission defect. `confirm()` follows its redirect
and reads the complete HTTP body. The server still owns the `delivery_reader` context
while sending that body; reader-pin release happens when the handler unwinds afterward.
Receiving all declared body bytes does not synchronize with that context exit.
The test immediately performs direct storage-fixture preview/commit, outside HTTP.
If the prior reader exits between those calls, the cleanup consent epoch changes
and the unchanged Product correctly returns `conflict`.

Before repository edits, a bounded external pytest plugin forced precisely that
interleaving in the original failing node using Events, without replacing Product
results or changing bytes. On development Windows 11 / CPython 3.13.7 it reproduced
the **same line-340 assertion**: preview epoch **49**, commit epoch **50**, identical
manifest and inventory, zero remaining pins, actual cleanup result `conflict`.
The raw hosted trace does not record epoch values, so its exact thread schedule is
not claimed to be recoverable; the controlled reproduction establishes the missing
synchronization and the legitimate rejection mechanism. This cross-platform
reproduction does not certify execution on hosted Ubuntu.

The correction is confined to `tests/test_automatic_learning_source_release.py`:
observe the existing service `delivery_reader` around the final confirmed GET,
signal an Event only after its context exits, and wait for that completion before
the direct fixture cleanup. The wait has a finite five-second diagnostic guard;
there is no sleep, retry, skipped test, weakened `saved` assertion, changed Product
timeout, or new exclusive-module assignment. All original source protection,
download-byte, no-analysis and independent manual-collection assertions remain.
The same controlled delayed-reader schedule then passed: preview/commit epoch
**50/50**, identical manifest/inventory, zero pins, actual result `saved`.

**Product code does not change in this follow-up.** The accepted bulk-read boundary,
original-byte checks, manifest/store/source binding, pins, reservations, CAS,
cleanup consent, final-delivery guards, quotas and original downloads remain exact.

#### Actual completed phases

Raw report inspection checked all executed node/phase records, absence of duplicate
execution, matching worker collections, and selected versus executed node sets.
The failed run was **104m40s** overall. GitHub step times were **103m27s** for Ubuntu
pytest and **80m03s** for Windows pytest; the platform matrix passed. Final `check`
correctly rejected `regression.result = failure` with
`reason=gate_prerequisites_invalid lookup=gate_prerequisites`.

| Existing report evidence | Ubuntu | Windows |
| --- | ---: | ---: |
| Complete collection, exit 0 | 12,437 | 12,437 |
| Collection wall seconds | 22.776 | 19.344 |
| Parallel selected/executed IDs | 12,342 | 12,342 |
| Matching parallel worker collections | 4 | 4 |
| Parallel passed / failed / skipped | 12,336 / 1 / 5 | 12,342 / 0 / 0 |
| Parallel wall seconds / exit | 6184.030 / 1 | 4655.972 / 0 |
| Exclusive execution | **Not run** | 95 passed |
| Exclusive wall seconds / exit | Absent | 125.364 / 0 |
| Validation entry-point wall seconds | 6206.870 | 4802.736 |

Ubuntu has no `pytest-exclusive.json`, `pytest-accounting.json` or
`pytest-performance.json`, as expected after the failed parallel phase. Its 95
unexecuted nodes are exactly the four exclusive modules: early rejection (6), local
Corpus web (27), unified rejection transport (37), and Match action placement (25).
No passing claim is made for them on Ubuntu. Windows has complete accounting and
performance reports and passed all **12,437** tests. Both environments report four
logical/process-usable CPUs and four workers. Windows Server remains distinct from
installed Windows 11/UAT evidence.

#### Existing-artifact cost findings

The following values are recomputed sums of per-test setup/call/teardown durations,
in **seconds**, not job wall time. The five most expensive modules are the same on
both OSes, with different ordering. Ubuntu ranks are shown first; Windows rank is
in parentheses. The Windows recomputation agrees with its performance sidecar.

| Module under `tests/` | Ubuntu setup / call / teardown | Ubuntu sum | Windows setup / call / teardown | Windows sum |
| --- | ---: | ---: | ---: | ---: |
| `test_automatic_learning_bulk_read.py` (1 / 1) | 1004.502 / 1575.159 / 1.812 | 2581.473 | 797.307 / 1193.426 / 1.657 | 1992.390 |
| `test_installed_cli.py` (2 / 3) | 0.039 / 2036.685 / 0.010 | 2036.735 | 0.136 / 1181.509 / 0.013 | 1181.659 |
| `test_automatic_match_learning_evidence.py` (3 / 2) | 21.769 / 1556.106 / 0.005 | 1577.881 | 17.020 / 1229.035 / 0.008 | 1246.063 |
| `test_automatic_match_evidence.py` (4 / 4) | 7.011 / 1154.386 / 0.009 | 1161.406 | 5.143 / 930.754 / 0.012 | 935.908 |
| `test_automatic_learning_delivery_receipt.py` (5 / 5) | 978.141 / 94.764 / 0.004 | 1072.909 | 741.046 / 71.421 / 0.005 | 812.473 |

All 16 bulk-read tests passed on both platforms. That module is the largest
file-grouped workload: **43m01.473s summed** on Ubuntu and **33m12.390s summed** on
Windows. It is about 39–40% setup and 60–61% call; teardown is negligible.
Its two list/maintenance tests account for **303.387 + 655.921s** of Ubuntu call
time and **226.360 + 507.729s** on Windows (warm receipt plus forced fallback).
Those bodies explicitly forbid Card analysis and archive writes. They exercise
repeated retained-result admission, strict scalar download/final-delivery checks,
I/O and rendering. They do not demonstrate expensive new Card analysis.

The genuine execution fixtures are already module-scoped. Each `archived` fixture
still publishes four candidates through separate `commit_candidate` calls, each
of which snapshots/admit-validates the growing archive, then snapshots again.
`consumer_archive` similarly republishes and captures a mixed five-Report store
per test. Thus the large setup totals include repeated archive construction and
retained-result loading, not repeated execution of every genuine analysis.
Delivery-receipt setup likewise dominates its module. The other evidence modules
and installed CLI contain mixed genuine execution/admission/transport workloads;
phase reports alone are not a profiler and cannot assign exact internal percentages.
The installed CLI cost is reported only, with no code or scope expansion.

For comparison, authenticated retrieval also inspected accepted #317 branch run
[`43320565632`](https://github.com/hnnng-w/skatmind/actions/runs/43320565632) at
`24e7dfe62b3544cdbb988b25d592083233ba2289`, artifacts **13995554183** (Ubuntu) and
**13996211819** (Windows), with matching API and summary commit identity. That run
passed both phases: Ubuntu **12,416 passed / 5 skipped**, Windows **12,421 passed**.
Its parallel wall times were **5803.094s / 5204.451s**, and exclusive times
**126.984s / 132.978s** (Ubuntu / Windows). #318 adds exactly the 16 bulk tests.
Both runs use CPython 3.13.15, four workers and four reported usable CPUs; the Windows
image is unchanged (`20261103.298.1`), while Ubuntu changes from
`20261101.360.1` to `20261111.370.1`.

The reported overall/pytest-step observations remain **100m33s → 104m40s** overall,
**99m19s → 103m27s** Ubuntu, and **89m24s → 80m03s** Windows. Different collections,
the missing Ubuntu exclusive phase, image differences and uncontrolled runner
conditions preclude a causal speedup claim. The new module was absent in #317,
not a zero-cost executed module. Comparable existing-module summed observations
include Match Learning evidence **1911.122 → 1577.881s** Ubuntu and
**1812.678 → 1246.063s** Windows, and delivery receipts **1270.982 → 1072.909s** /
**1189.881 → 812.473s**. These do not establish overall CI acceleration.

At most two subsequent cost-reduction candidates, **not implemented here**:

1. Batch genuine fixture publication into one normal reserved object/manifest
   transaction per fresh disposable store, followed by strict admission, instead
   of snapshotting every growing prefix. Keep genuine captured executions, fresh
   owners, independent writable roots and all corruption/cleanup isolation.
2. Separate mixed-list work assertions from exhaustive scalar download sweeps:
   retain the mixed archive for bulk selection/counts and use minimal genuine
   family-specific archives for every original-byte/fallback HTTP assertion.
   Preserve all family, unavailability, large-archive and final-delivery behaviors;
   introduce no cross-request Product cache or weakened validation.

#### Correction-only local validation

The actual diff is this documentation record plus the one test body and its local
imports. Complete affected selection is therefore only
`tests/test_automatic_learning_source_release.py`; no shared fixture, Product caller
or workflow changed. The prior 29-module selection is not repeated. This module is
not exclusive; local two-worker file grouping remains in use and workers must exit
before explicit Quick. No CI run or additional timing-only run was started.

The controlled pre-edit failure took **161.81s**; the synchronized controlled node
passed in **238.36s**. These are diagnostic lifecycle executions, not speedup
measurements. The complete affected module passed **13 tests, no skips or warnings,
in 437.23s**, with the existing two-worker file-grouped policy; because only one
module is selected, its tests stay together on one worker. There is no relevant
exclusive phase to execute. All validation invocations use **7,200,000 ms**.
No hosted Ubuntu execution of the
correction is claimed; new exact-commit hosted gates remain required. #318 stays
open, hosted and installed acceptance remain pending, and accepted #316/#317
evidence remains intact. No UAT build or maintainer UAT data/environment is used.

Exact validation commands (`$E` abbreviates the verified external parent):

```powershell
$E = 'C:\Users\HENNIN~1\AppData\Local\Temp\opencode'
# Diagnostic plugin outside the repository: force the prior HTTP reader's release
# between preview/commit (old test), or during the new completion wait (fixed test).
$env:PYTHONPATH = $E
py -3.13 -m pytest tests/test_automatic_learning_source_release.py::test_shared_evidence_and_independent_manual_copy_keep_original_sources -p issue318_cleanup_race -q -s -p no:cacheprovider --basetemp "$E\318-ci-red" --junitxml "$E\318-ci-red.xml"
py -3.13 -m pytest tests/test_automatic_learning_source_release.py::test_shared_evidence_and_independent_manual_copy_keep_original_sources -p issue318_cleanup_race -q -s -p no:cacheprovider --basetemp "$E\318-ci-controlled-fixed" --junitxml "$E\318-ci-controlled-fixed.xml"
# Separate ordinary invocation, without the diagnostic plugin/PYTHONPATH override:
py -3.13 -m pytest tests/test_automatic_learning_source_release.py -q -n 2 --dist=loadfile --max-worker-restart=0 --durations=10 -p no:cacheprovider --basetemp "$E\318-ci-affected" --junitxml "$E\318-ci-affected.xml"
function python { & 'C:\Users\Henning-DT\AppData\Local\Programs\Python\Python313\python.exe' @args }
.\scripts\check.ps1 -Mode Quick
```

Artifact analysis used only already downloaded `summary.json`, collection and phase
reports/logs through the external read-only `analyze_318_reports.py`; it performed
no test execution or new performance measurement.

Final explicit Quick **passed, exit 0, in 33.105s**: Ruff 1.519s, schema parity
0.138s, input examples 5.228s. Logs are in
`C:\Users\Henning-DT\AppData\Local\Temp\skatmind-check-_g2s1zxo`; its source digest is
`6375fc3a1fbf894808ab46a7697ce7871cc0f13d2444009616d13f410f8f68ba`.
Only this documentation result was added after Quick. The tested correction is
unchanged. No local Full, new Actions run, installed acceptance or UAT execution
was performed. Quick does not certify full regression or installation behavior.

Final status: **locally validated; new exact-commit hosted and installed acceptance
pending**. Starting and ending HEAD remain
`81d31e7f53c54b2fdde058bc6d5de272dbe789c7` on
`bug/318-learning-bulk-read`. The only changed repository files are this existing
verification record and `tests/test_automatic_learning_source_release.py`, both
unstaged/uncommitted. This test-only correction adds no new installed Product
criterion; the original #318 installed multi-item acceptance remains pending.

## Scope and acceptance

This implements S1 of the accepted
[Issue #308 contract](automatic_learning_integration_contract.md), sections 4–6.
It supplies private identities, a durable bounded object archive, an authoritative
manifest, staged-publication reservations, reader pins and explicit cleanup.
Product code changes are additive. Existing Session, Match, manual Corpus,
Request/Result/download bytes, schemas, Public APIs, recommendation behavior and
browser behavior use their existing implementations.

S1 does not capture an execution, create a saved Historical Review, discover
automatic membership, prepare artifacts or provide a new Learning page. All
source/Report semantic adapters are still unavailable. A storage-valid synthetic
payload is never an accepted genuine Report. The original #308 acceptance remains
documentation-only; accepted #292–#307 scopes and evidence remain intact.

Exact-commit branch/main `check` and `v1-supported-platform-matrix`, followed by
maintainer installed service acceptance, remain required. #208 remains open;
UAT-01 is not globally accepted and formal UAT-02–12 remain paused. Recommendation
adaptation is a later goal. This stage does not authorize release preparation.

## Entry points and layering

The private `skatmind.app_web.automatic_learning` module exposes:

* `automatic_learning_root_v1(home)` — pure resolution from an exact
  `ManagedHomeV1` to its separate `automatic-learning` child;
* `initialize_managed_automatic_learning_v1(home)` — explicit initialization;
* `resume_managed_automatic_learning_v1(home)` — strict read-only reopen with a
  fresh process-local owner.

These services have no browser or startup caller. `prepare_managed_home_v1`
continues to create exactly `sessions`, `matches`, `corpora`. The automatic root
is neither a fourth discovered category nor a manual Corpus. Existing 2,048-item
discovery limits are unchanged; complete scans and capped-scan handling are S4.

`skatmind.automatic_learning_store` supplies the underlying explicit-root
`initialize_automatic_learning_store_v1`, `resume_automatic_learning_store_v1`
and `resolve_automatic_learning_root_v1`. A returned `AutomaticLearningStoreV1`
supports:

| Method | Boundary |
| --- | --- |
| `snapshot()` | Bounded strict manifest/object validation, individual quarantine diagnostics, orphan/temporary inventory and retained-byte accounting; no repair or preparation |
| `read_object(reference)` | Bounded storage-envelope read, including a complete orphan; **not** semantic evidence admission |
| `read_evidence(evidence_id)` | Requires an indexed execution identity, then raises `UnsupportedEvidenceError` in S1; no typed Report decoder is registered |
| `begin_candidate(objects)` | Reserves exact object bytes and existing dependency closure; atomically supersedes this owner's prior candidate after successful quota validation |
| `release_candidate(candidate)` | Explicitly releases only the matching active reservation; does not delete published objects |
| `publish_object(object, candidate=...)` | Dependency-first, immutable no-clobber publication; `saved`, `unchanged` or local-process-busy `conflict`; does not register evidence |
| `update_manifest(requested, expected_manifest=..., candidate=...)` | Complete manifest transaction with exact expected fingerprint, next revision and dependency validation; returns `WriteResultV1` with `saved`, `unchanged` or `conflict` |
| `pin_objects(references, expected_manifest=...)` | Context manager retaining the exact indexed dependency closure through caller storage delivery |
| `preview_cleanup(expected_manifest=..., remove_evidence_ids=(), release_source_version_ids=())` | Exact owner-bound preview with manifest, inventory stamps, affected execution identities and deletion list |
| `commit_cleanup(preview)` | Rechecks preview/manifest/inventory, commits reference removal first, then removes only safe owned unreferenced files |

Consumers must release abandoned candidates explicitly. Superseded candidates
cannot publish a manifest or clear a newer reservation. Candidates and pins are
process-local capabilities, never restart authority. These pins protect storage
lifetime; S4/S5 must still implement source/owner/attempt/final-delivery guards.
Saved and unchanged candidate commits release that exact candidate. Resume also
rechecks the authoritative manifest after object validation and conflicts on a
concurrent replacement, without an automatic retry.

## Format and identities

All persisted records/envelopes use private version `1`, strict complete field
sets and exact types (including rejecting booleans as integers). Canonical JSON
is finite, ASCII-escaped UTF-8, sorted-key, compact JSON with one final newline
for stored files. Duplicate keys, BOMs, invalid UTF-8, nonfinite constants and
overflowing numbers are rejected. The manifest accepts equivalent finite JSON
formatting; immutable objects require their exact canonical bytes.

```text
<explicit managed home>/automatic-learning/
    .coordination.lock          # one-byte local OS advisory coordination file
    manifest.json              # authoritative private version-1 document
    sources/<sha256>.json
    reports/<sha256>.json
    generations/<sha256>.json
```

Owned temporary names are `.auto-<32 lowercase hex digits>.tmp`, located beside
their destination. They are never candidate objects. Other filenames are never
cleanup targets. Initialization requires an absent root and an existing non-link
parent. A partially initialized existing root requires explicit human recovery;
resume/initialization never silently repairs it or replaces an invalid manifest.

`automatic_learning_contracts.py` defines:

* `SourceKeyV1`: family (`match`, `session`, `historical_review`) plus stable
  Product ID. `SourceVersionV1` adds source contract/version and exact retained
  content fingerprint. `SourceRecordV1.revision` is descriptive, not identity.
* `IdentityScopeV1`, `EntityReferenceV1`, `OriginBindingV1`: separate source-local
  namespaces or explicit shared identity claims, original Game/Player IDs and a
  required retained proof reference/validator version for origin/binding claims.
  A source-local namespace equals its logical source-key fingerprint. Independent
  future guided Reviews can retain the same `frontend-historical-review` and
  `frontend-forehand` literals without sharing identity. Corrections retain their
  source/scope. No label/prefix establishes origin, and **no retained binding is
  trusted by S1**; its future typed validator must validate the proof first.
* `SituationV1`: exact source-version, original Game/actor, decision index,
  observed Card and information cutoff; Session situations additionally require
  both original Checkpoint and accepted-Play fingerprints.
* `ObjectRefV1` / `ObjectEntryV1`: fixed area, kind, codec version, fingerprint,
  exact byte size and checked dependency references. The manifest must contain
  the exact acyclic root closure, without duplicate identities or dangling edges.
* `EvidenceEntryV1`: separate Decision, rollout and Historical classes. Its exact
  identity binds original source version and complete envelope reference, not its
  optional semantic fingerprint. Distinct exact envelopes remain distinct.
* `ExclusionV1`, `SkippedSituationV1`, `GenerationV1`: explicit exclusions/skips,
  complete ordered source/evidence selection, Corpus/Dataset IDs, Catalog revision,
  seed, partition weights, named adapter/builder versions and derived fingerprints.
  A descriptor selects at most one version per logical source and exactly its
  selected source/envelope dependencies. It stores no prepared artifact bundle.
* `ManifestV1`: stable generated automatic-space ID, revision, closed object index,
  archived source versions, binding claims, evidence index, source exclusions,
  separately nullable current and previous generation descriptors. Retirement
  never promotes a previous descriptor into current.

SHA-256 domains start with `skatmind\0automatic_learning\0` and separately identify
logical sources, source versions, execution bindings, origin bindings, objects,
manifests and cleanup inventories. Paths, filenames, labels and timestamps are
not source identity. Filesystem stamps only detect mutation and guard cleanup.
Original Request/Result IDs and bytes are not rewritten. Later adapters may retain
exact delivered payloads inside their own envelopes without changing public bytes.

`StoredObjectV1` in `automatic_learning_objects.py` validates only the storage
envelope and finite opaque payload. Reserved source/report discriminators are
listed in `SOURCE_KINDS` and `REPORT_KINDS`; future/unknown codecs are not silently
accepted as compatible execution contracts. Generation descriptors have a strict
structural decoder, but they cannot authorize derived output or evidence admission.

## Limits, coordination and commit boundary

Production constants are independently tested:

* **16,777,216 bytes** per stored source/envelope (also applied to descriptors),
  with a separately bounded **16 MiB manifest** read/write;
* **536,870,912 bytes** of retained objects and staged object work across all three
  object directories, including old dependencies, complete orphans and interrupted
  object temporaries;
* **2,048** indexed ordinary Decision entries, **2,048** rollout entries and
  **2,048** Historical entries, each globally per automatic space;
* current plus one previous generation descriptor;
* one active preparation candidate per owner, with explicit supersession.

The manifest/coordination metadata is separate from retained object accounting.
This permits a manifest-first cleanup at the exact object quota. Old unreferenced
generation objects still count as retained bytes until explicit cleanup. Existing
over-limit stores can be inspected and reduced; no data is silently truncated.
`StoreLimitsV1` permits only smaller injected limits for focused tests.

All owners for the same root inode share a process-local mutation lock, pending
byte reservations and reader pins. Equal pending objects reserve their missing
bytes once; distinct reservations must fit together. A nonblocking OS advisory
lease (`msvcrt` on Windows, `flock` on Linux) blocks other cooperating processes'
mutations while a mutation, candidate or reader pin is active. Busy publication,
manifest and cleanup commits return `conflict`; reservation/preview/pin boundaries
raise `StoreBusyError`. No waiting/retry/merge loop is introduced. Process death
releases the OS lease. This is local cooperation, not distributed coordination or
protection against uncontrolled writers bypassing the service.

All owned paths and ancestors must be regular non-link directories/files;
symlinks, Windows junctions and reparse points are rejected. Open-file identity
and post-read stamps are checked. Reads request at most `limit + 1` bytes even
after a successful size check. No unbounded Corpus file-reader is reused.

Publication flushes/fsyncs a same-directory temporary, then uses a hard-link
no-clobber publication and validates an occupied winner. Differing/corrupt winners
are never overwritten. Complete dependency objects precede their manifest
references. Updates validate newly introduced references and their whole closure;
unchanged quarantined entries may remain while independent entries are removed or
added. A new generation cannot use a corrupt/missing dependency.

The expected manifest is checked on entry and again immediately before atomic
`os.replace`. Exact unchanged content is idempotent without a revision bump.
**Replacement is the commit boundary.** Before replacement, failure preserves the
old authoritative manifest; complete unreferenced objects are orphans. After
replacement, even a failed return, process-local installation or subsequent load
leaves the new manifest authoritative. No rollback path removes a committed
manifest or overwrites another writer's newer commit. Directory fsync is
best-effort where the operating system does not support it.

## Restart, quarantine and explicit cleanup

Resume creates a new owner and validates all referenced objects/dependencies.
Invalid top-level structure, versions, references or fingerprint block the store
with value-free errors. The manifest is never replaced by an empty one.
Individual objects report `missing` or `corrupt` storage status; independently
intact entries remain available for storage inspection. Consumption statuses
distinguish those failures, `dependency_unavailable` and `unsupported`. In S1,
`available_evidence_ids` and `trusted_binding_ids` are always empty. Unknown
source/Report/producer contracts require later typed adapters. No evaluator,
reconstruction or derived preparation runs on resume or passive reads.

Default cleanup touches only owned unreferenced immutable objects/temporaries.
Explicit evidence removal retires every dependent current/previous descriptor
before deletion. Original source records remain retained until separately
released; releasing a source still needed by another Report is rejected. Reader
pins and active candidate dependencies remain protected. Exact preview ownership,
manifest fingerprint, process epoch and full file inventory are rechecked.
Competing work conflicts. Deletion rechecks the authoritative manifest and each
file immediately before unlinking. Interrupted deletion leaves only harmless
unreferenced remnants. No recordings, independent collections, external exports,
unknown filenames or linked paths are cleanup targets. Cleanup never runs on
startup and has no age-based eviction policy or UI in S1.

## Development validation and affected-module inventory

Development interpreter: CPython **3.13.7**, outside the installed UAT environment.
The ambient `python` executable was an App Execution Alias; use `py -3.13` and the
documented PowerShell function binding for Quick. Every validation invocation uses
a 7,200,000 ms harness timeout. Logs, pytest caches and disposable evidence stay
outside the repository: pytest evidence under `%TEMP%\opencode`, and Quick logs
under `%TEMP%\skatmind-check-*`.

The complete affected inventory is **15 test modules**:

* New service/contract/lifecycle/integration coverage:
  `test_automatic_learning_contracts.py`, `test_automatic_learning_store.py`,
  `test_automatic_learning_lifecycle.py`, `test_automatic_learning_managed_service.py`.
* Managed-home/discovery contract compatibility:
  `test_unified_local_app_contracts.py`, `test_unified_local_app_managed_items.py`.
* Existing persistence-byte/codec/contract compatibility:
  `test_session_persistence.py`, `test_session_persistence_codec.py`,
  `test_session_persistence_contracts.py`, `test_match_workspace_persistence.py`,
  `test_match_workspace_persistence_codec.py`, `test_match_workspace_persistence_contracts.py`,
  `test_learning_corpus_persistence.py`, `test_learning_corpus_persistence_codec.py`,
  `test_learning_corpus_persistence_contracts.py`.

This inventory follows the new service's only existing Product dependency
(`ManagedHomeV1`), the preserved discovery categories and the three explicit
persistence compatibility requirements. No existing runtime caller is rewired.
The byte-preservation test creates valid synthetic Session/Match/manual-Corpus
fixtures and compares their bytes around initialization, publication, resume and
cleanup, with analysis/preparation entry points prohibited. Storage fixtures are
synthetic opaque JSON; they execute no card evaluator.

None of these modules is in the four-module exclusive validation set. No browser,
JavaScript-disabled, zoom or accepted UAT sequence retest is introduced. Local Full,
distribution builds and unrelated suites are excluded by this task's explicit
validation boundary. The execution record below distinguishes intermediate passes,
corrections, repeats and final results.

### Local execution record (2026-11-01)

**Locally validated; exact-commit hosted CI and maintainer installed service
acceptance pending.** Expected and actual branch are
`feat/309-automatic-learning-store`. Expected starting, actual starting and final
HEAD are all `e80af537c8ad37215ac5ece65b3faa50c99604d9`. The starting worktree was
clean; there was no baseline substitution. Changes remain unstaged/uncommitted.

| Invocation | Actual outcome | Elapsed |
| --- | --- | ---: |
| Four new modules, focused pass 1 | 95 passed, 3 skipped | 16.90 s |
| Four new modules, focused pass 2 after lifecycle additions | 99 passed, 3 skipped | 20.93 s |
| Four new modules, focused pass 3 after cleanup/path/process coverage | 103 passed, 3 skipped; two Windows console-decoding thread warnings | 22.17 s |
| Junction-only correction, warnings as errors | 2 passed, 29 deselected, no warnings | 0.50 s |
| All 15 complete affected modules, first pass | 359 passed, 4 skipped | 23.05 s |
| Quick, first pass | Ruff, schema parity and input examples passed | 4.447 s |
| Final-review candidate-release/resume-race tests | 2 passed, 31 deselected | 0.86 s |
| All 15 complete affected modules, final repeat after those two fixes | **361 passed, 4 skipped** | **14.75 s** |
| Quick, final repeat | **Passed**: Ruff 0.128 s, parity 0.084 s, examples 2.793 s | **3.405 s** |

The final inventory contains **365 distinct tests**, including 108 new-module
tests (105 passed, 3 skipped). Repeats above are not additional distinct coverage.
Across seven pytest invocations there were 1,021 passing executions and 17 skip
events: 361 distinct passing tests and four distinct skipped tests. No pytest
invocation failed. Four actual symlink checks were skipped for this Windows
account's missing symlink privilege (three new tests and one existing managed-item
test); the two actual Windows junction checks passed. Junction subprocess output
was changed to binary capture to remove the intermediate console-encoding warnings.
The final affected pass had no warnings. No exclusive module was affected/run;
both parallel-worker runs completed before subsequent checks.

Three standalone focused Ruff invocations preceded Quick: the first found 25
style/import issues, the second found two remaining line-length issues, and the
third passed. Both Quick Ruff stages then passed. The initial ambient `python`
environment probe failed because it was an App Execution Alias; the development
`py -3.13` probe succeeded. Neither is a pytest result. No local Full, unrelated
suite, distribution/install/UAT build, hosted CI or installed acceptance was run.

For readability the following commands use `$E` for the exact external evidence
prefix and PowerShell arrays for the **same expanded module order and arguments**
used in the invocations:

```powershell
$E = 'C:\Users\HENNIN~1\AppData\Local\Temp\opencode'
$Focused = @(
  'tests/test_automatic_learning_contracts.py',
  'tests/test_automatic_learning_store.py',
  'tests/test_automatic_learning_lifecycle.py',
  'tests/test_automatic_learning_managed_service.py'
)
$Affected = $Focused + @(
  'tests/test_unified_local_app_contracts.py',
  'tests/test_unified_local_app_managed_items.py',
  'tests/test_session_persistence.py',
  'tests/test_session_persistence_codec.py',
  'tests/test_session_persistence_contracts.py',
  'tests/test_match_workspace_persistence.py',
  'tests/test_match_workspace_persistence_codec.py',
  'tests/test_match_workspace_persistence_contracts.py',
  'tests/test_learning_corpus_persistence.py',
  'tests/test_learning_corpus_persistence_codec.py',
  'tests/test_learning_corpus_persistence_contracts.py'
)
py -3.13 -m pytest @Focused -q -p no:cacheprovider --basetemp "$E\309-focused-1" --junitxml "$E\309-focused-1.xml"
py -3.13 -m pytest @Focused -q -p no:cacheprovider --basetemp "$E\309-focused-2" --junitxml "$E\309-focused-2.xml"
py -3.13 -m pytest @Focused -q -p no:cacheprovider --basetemp "$E\309-focused-3" --junitxml "$E\309-focused-3.xml"
py -3.13 -m pytest tests/test_automatic_learning_store.py -k windows_junctions -q -W error -p no:cacheprovider --basetemp "$E\309-junction-retest" --junitxml "$E\309-junction-retest.xml"
py -3.13 -m pytest @Affected -q -n 2 --dist=loadfile --max-worker-restart=0 -p no:cacheprovider --basetemp "$E\309-affected" --junitxml "$E\309-affected.xml"
function python { & 'C:\Users\Henning-DT\AppData\Local\Programs\Python\Python313\python.exe' @args }
.\scripts\check.ps1 -Mode Quick
py -3.13 -m pytest tests/test_automatic_learning_store.py -k "unchanged_commit_releases or resume_detects_manifest_change" -q -p no:cacheprovider --basetemp "$E\309-final-lifecycle" --junitxml "$E\309-final-lifecycle.xml"
py -3.13 -m pytest @Affected -q -n 2 --dist=loadfile --max-worker-restart=0 -p no:cacheprovider --basetemp "$E\309-affected-final" --junitxml "$E\309-affected-final.xml"
.\scripts\check.ps1 -Mode Quick
```

Standalone Ruff used `py -3.13 -m ruff check` with the six new production modules,
`tests/automatic_learning_helpers.py` and the four new test modules. Quick evidence
directories are `%TEMP%\skatmind-check-ybn629wo` (first) and
`%TEMP%\skatmind-check-lj6695rd` (final). The final Quick source digest is
`554ddc3eb94cc6291c0e6ab40aa79d9da0526e5c0fb326b20ba70a67306efda9`; this execution
record was added afterward as documentation only. The final review includes every
changed/new file and whitespace checking of tracked and untracked additions.
`git diff --check` passed. Untracked files were checked with
`git diff --no-index --check -- NUL <file>` and produced no diagnostics. The first
wrapper incorrectly treated the normal no-index difference exit code `1` as a
whitespace failure; the corrected wrapper accepts `0`/`1` only with empty output
and passed for all twelve new files. This was a check-wrapper correction, not a
source whitespace defect.

## Strict-resume consistency correction (Issue #309 follow-up)

This is a bounded S1 correction on the expected/actual branch
`feat/309-automatic-learning-store`, starting at
`b2d0bb95c9029666e0c3934f03df7178132811d4` with a clean worktree. The maintainer
reported that branch CI run `41352058480` passed all 23 jobs for that commit.
That evidence does not cover this subsequent correction. The historical S1
execution record above and #308's documentation-only acceptance remain unchanged.

### Confirmed finding and correction

Before Product edits, an external synthetic reproduction on development CPython
**3.13.7** confirmed both published-code findings:

1. A Match `SourceRecordV1` referenced an exact object with known kind
   `session_source`.
2. A Match `EvidenceEntryV1` used evidence class `rollout` while referencing its
   exact known `match_decision` envelope.

Both had valid object bytes, dependency references and manifest fingerprints.
Normal publication rejected both, but manifest construction, `resume_manifest`
and full `resume_automatic_learning_store_v1` accepted them. After resume, the
unchanged update returned `unchanged`. The reproduction also verified that all
disposable store bytes remained unchanged by those operations.

`ManifestV1` now shares a private known-kind compatibility check for its source
and evidence bindings. Existing codec and publication paths already reconstruct
this contract. `manifest_bytes` also revalidates the contract before serialization,
including defensively supplied inconsistent in-memory values. Known contradictory
bindings fail with the existing value-free diagnostics:

* `Source family and stored kind disagree.`
* `Evidence family and stored kind disagree.`

A future codec version does not erase a known kind's family/class meaning.
Unfamiliar future kinds and compatible known kinds with unfamiliar codec versions
remain retainable as unsupported. The existing stricter publication restriction
on **newly introduced unfamiliar kinds** remains unchanged; retaining such an
already archived unsupported entry does not admit genuine Report evidence.

Malformed wire regression fixtures calculate their fingerprints independently of
the strengthened manifest constructor/serializer. Tests cover constructor/codec
rejection, defensive serialization and publication rejection, full resume and
the formerly accepted unchanged-update path. Rejected loading preserves the exact
manifest, object files and directory inventory. Positive cases cover all six
reserved source-family/evidence-class combinations plus unfamiliar source kinds,
envelope kinds and codec versions. All remain outside semantic Report/trusted
binding admission. Valid canonical manifest bytes are preserved.

The two Product edits are confined to `automatic_learning_contracts.py` and
`automatic_learning_objects.py`. Store transactions, identity rules, dependency
closure, no-clobber/CAS, post-commit preservation, quotas, candidates, reader pins,
cleanup and existing recording/manual-Corpus persistence are unchanged. No S2–S7
adapter, UI, public API, storage feature or migration is introduced.

### Follow-up validation inventory and evidence

The complete affected inventory is exactly:

* `tests/test_automatic_learning_contracts.py`
* `tests/test_automatic_learning_store.py`
* `tests/test_automatic_learning_lifecycle.py`
* `tests/test_automatic_learning_managed_service.py`

The contract is consumed only by the private object/IO/store modules. The only
existing integration caller is `app_web/automatic_learning.py`, covered by the
managed-service test, including its unchanged Session/Match/manual-Corpus byte
checks. Import/caller inspection found no additional affected test module or
exclusive module. The broader initial S1 compatibility inventory above is
historical evidence, not a reason to rerun unrelated modules for this fix.

All commands use development CPython 3.13 and a 7,200,000 ms harness timeout.
The baseline reproduction script, pytest XML and disposable stores are outside
the repository under `%TEMP%\opencode`. No real managed data, installed UAT,
installed service smoke, browser retest, local Full or unrelated suite was used.
**Locally validated; new exact-commit hosted CI and maintainer installed service
acceptance pending.** Starting/current HEAD remains
`b2d0bb95c9029666e0c3934f03df7178132811d4`; all six intended changed files remain
unstaged/uncommitted. The changed-file inventory is:

* `src/skatmind/automatic_learning_contracts.py`
* `src/skatmind/automatic_learning_objects.py`
* `tests/automatic_learning_helpers.py`
* `tests/test_automatic_learning_contracts.py`
* `tests/test_automatic_learning_store.py`
* `docs/automatic_learning_store.md`

| Invocation | Actual result | Elapsed |
| --- | --- | ---: |
| External pre-Product-edit baseline reproduction | 2 passed, confirming both gaps and publication rejection | 5.64 s |
| New rejection regressions before Product edits | 8 expected failures, 2 publication-rejection passes, 86 deselected | 1.00 s |
| Focused corrected negative/positive compatibility cases | 20 passed, 76 deselected | 3.72 s |
| Four complete automatic-Learning modules, two file-grouped workers | **125 passed, 3 skipped** | **14.47 s** |
| Explicit `.\scripts\check.ps1 -Mode Quick` | **Passed** | **28.377 s** |

The final suite comprises **128 distinct repository tests**, including all 20 new
regression/compatibility cases. The focused 20 are repeated coverage within that
complete pass, and the initial red 10 are a subset of those 20. The two external
baseline reproduction cases are separate historical-defect evidence, not extra
corrected-suite coverage. The three complete-suite skips are the existing actual
symlink checks unavailable to this Windows account; actual Windows junction tests
passed. The final complete pass had no failures or warnings. No exclusive module
was affected, and the workers exited before Quick.

One standalone targeted Ruff invocation found three test-only line-length issues;
they were corrected before the complete-module pass. The final Quick Ruff stage
passed in 0.229 s, packaged-schema parity in 0.129 s, and input examples in 2.846 s.
Quick's reported total wall time was 28.377 s; the remaining overhead is not
attributed to an individual stage. No other intermediate failure occurred in this
follow-up. The expected pre-correction regression failures are recorded separately
above. Final `git diff --check` and changed-file review passed.

Commands below use `$E` only to abbreviate the exact external path; module order,
flags, arguments and evidence filenames match the actual invocations:

```powershell
$E = 'C:\Users\HENNIN~1\AppData\Local\Temp\opencode'
py -3.13 -c "import sys; print(sys.executable); print(sys.version)"
py -3.13 -m pytest "$E\test_309_strict_resume_baseline.py" -q -s -p no:cacheprovider --basetemp "$E\309-resume-baseline" --junitxml "$E\309-resume-baseline.xml"
py -3.13 -m pytest tests/test_automatic_learning_contracts.py tests/test_automatic_learning_store.py -k known_binding_mismatch -q -p no:cacheprovider --basetemp "$E\309-resume-red" --junitxml "$E\309-resume-red.xml"
py -3.13 -m pytest tests/test_automatic_learning_contracts.py tests/test_automatic_learning_store.py -k "known_binding_mismatch or known_binding_combinations or future_bindings" -q -p no:cacheprovider --basetemp "$E\309-resume-focused" --junitxml "$E\309-resume-focused.xml"
py -3.13 -m ruff check src/skatmind/automatic_learning_contracts.py src/skatmind/automatic_learning_objects.py tests/automatic_learning_helpers.py tests/test_automatic_learning_contracts.py tests/test_automatic_learning_store.py
py -3.13 -m pytest tests/test_automatic_learning_contracts.py tests/test_automatic_learning_store.py tests/test_automatic_learning_lifecycle.py tests/test_automatic_learning_managed_service.py -q -n 2 --dist=loadfile --max-worker-restart=0 -p no:cacheprovider --basetemp "$E\309-resume-complete" --junitxml "$E\309-resume-complete.xml"
function python { & 'C:\Users\Henning-DT\AppData\Local\Programs\Python\Python313\python.exe' @args }
.\scripts\check.ps1 -Mode Quick
git diff --check
```

Quick logs are in `%TEMP%\skatmind-check-xgtho0m4`. Its source digest is
`0a02cc8e919c70ed3b1c649599605556672a81f78d6450f8c40bce39f2dbe474`; these final
documentation-only results were appended after that check. Local Full was not run
under the explicit follow-up validation boundary. New hosted CI and installed
service acceptance were not performed or claimed.

Keep #309 open for new exact-commit branch/main `check` and
`v1-supported-platform-matrix` evidence and maintainer installed service
acceptance. Accepted #292–#307 scopes and #308's documentation acceptance remain
intact. #208 remains open; UAT-01 is not globally accepted, formal UAT-02–12 remain
paused, and release preparation is not authorized.

## Maintainer-only installed service smoke (documented, not executed here)

After exact-commit hosted gates, use an independently installed build's CPython
3.13 interpreter, from an external directory, with a **new disposable data home**.
This is an installed private-service acceptance check, not a public CLI or a
browser/UAT-sequence test. The agent does not build, install or launch it.

1. Create a fresh `%TEMP%\skatmind-309-smoke-<unique>` home containing only valid
   **synthetic** Session and Match persistence fixtures in `sessions/` and
   `matches/`. Use the existing installed persistence APIs or previously prepared
   synthetic fixtures; do not copy real managed data. Keep the fixture filenames
   and expected bytes for the receipt.
2. Save the following as an external `store-smoke.py`. Run it with the installed
   interpreter and that disposable home, with no checkout `PYTHONPATH`:

   ```powershell
   & $InstalledPython "$env:TEMP\store-smoke.py" $DisposableHome
   ```

   ```python
   import sys
   from pathlib import Path
   from unittest.mock import patch

   import skatmind.automatic_learning_io as io
   from skatmind.app_web.automatic_learning import (
       initialize_managed_automatic_learning_v1,
       resume_managed_automatic_learning_v1,
   )
   from skatmind.app_web.managed_data import prepare_managed_home_v1
   from skatmind.automatic_learning_codec import canonical_json
   from skatmind.automatic_learning_objects import StoredObjectV1
   from skatmind.learning_corpus_persistence import initialize_learning_corpus_directory_v1

   home = prepare_managed_home_v1(Path(sys.argv[1]))
   assert tuple(home.category("sessions").path.glob("*.json"))
   assert tuple(home.category("matches").path.glob("*.json"))
   initialize_learning_corpus_directory_v1(
       home.category("corpora").path / "manual-smoke", corpus_id="synthetic-manual"
   )
   before = {p: p.read_bytes() for category in home.categories
             for p in category.path.rglob("*") if p.is_file()}
   store = initialize_managed_automatic_learning_v1(home)
   original = store.snapshot().manifest
   assert resume_managed_automatic_learning_v1(home).snapshot().manifest == original
   obj = StoredObjectV1(area="sources", kind="match_source", codec_version=1,
                       payload=canonical_json({"synthetic_storage_probe": True}))
   candidate = store.begin_candidate((obj,))
   original_write = io.write_temporary

   def interrupted(directory, raw):
       original_write(directory, raw[:20])
       raise OSError("synthetic staged-write interruption")

   try:
       with patch.object(io, "write_temporary", interrupted):
           store.publish_object(obj, candidate=candidate)
   except OSError:
       pass
   else:
       raise AssertionError("Expected the injected interruption")
   finally:
       store.release_candidate(candidate)
   reopened = resume_managed_automatic_learning_v1(home)
   result = reopened.snapshot()
   assert result.manifest == original
   assert result.available_evidence_ids == ()
   assert len(result.temporary_names) == 1 and result.orphan_names == ()
   assert all(path.read_bytes() == raw for path, raw in before.items())
   print("PASS: initialize/reopen, interrupted staging, manifest and existing bytes")
   ```

3. Record installed package path/version, exact commit/build identity, interpreter,
   disposable path, synthetic fixture identities and actual assertions/output.
   Optionally preview/commit cleanup against the reopened manifest to remove the
   owned partial temporary. Retain the receipt outside the repository. The expected
   output above is an instruction, **not an executed acceptance result**.

## Remaining stages

S2 must supply genuine Match Decision capture/resume with exact original-source
validation and retained bytes. S3 supplies the separate rollout codec/capture.
S4 supplies complete automatic discovery, authoritative selection, original-source
eligibility, recipe execution and generation/final-delivery guards. S5 supplies
the bilingual player-facing workflow and maintenance controls. S6/S7 supply native
Session and saved Historical Review adapters, including validated guided origin
and source-local identity retention. None is completed by this foundation.

## Disposable archive test-cost correction (Issue #319)

This test/docs-only follow-up starts and ends at
`11578bffc9779f52db1b5ffb6a93449bfb421abc` on the maintainer-created
`task/319-learning-test-fixtures`; branch inspection identified issue **#319**.
The initial index/worktree was clean. The intended unstaged/uncommitted files are
`tests/test_automatic_learning_bulk_read.py`,
`tests/test_automatic_learning_delivery_receipt.py`, the new test-only
`tests/learning_archive_fixture_helpers.py`, and this appended record.
Only those two repository modules import the helper. The existing broadly used
`commit_candidate`, `retain_fixture`, and `rewrite_same_metadata` are unchanged.

### Construction and preserved assertions

Fresh empty disposable archives now use one normal reservation, dependency-first
immutable object publication and one manifest CAS. Stable deduplication compares
complete objects and exact SourceRecords/EvidenceEntries, rejects contradictory
duplicates, and releases reservations on failure. Historical heads retain two
independent source-local identities, exact source/version/evidence bindings and
Product-order sorting despite equal original public IDs and Request/Result bytes.
The four-Report store still has seven objects; the five-Report consumer store has
nine. Each test retains fresh writable storage, owners and process-local state.
The necessary final snapshot/controller capture strictly admits the completed
store. Receipt setup measures Update's ordinary owner initialization separately,
then still performs the real `service.update()` and a fresh receipt capture.
No extra populated snapshot is added solely for the batch helper.

Old-to-new coverage mapping (all original **16 bulk + 18 receipt** cases retained):

* `test_native_lists_and_maintenance_use_one_bulk_phase_with_original_content`
  retains both mixed five-Report cases: family selection, order, captions, tokens,
  Historical source/evidence links, bulk work, unavailable evidence, passive
  no-analysis/no-write checks and exact cleanup consent after reader pins end.
  Only its scalar download loop moves to six
  `test_native_original_downloads_in_minimal_family_archive[family-fallback]`
  cases: both original Match candidates (including unavailable Search), the
  original Session candidate, and both independent Historical heads. The same
  **20 HTTP status-200/exact-byte comparisons** remain: 4 Match + 2 Session +
  4 Historical per receipt mode. Route/token assertions, exact bindings and passive
  no-analysis/no-write checks accompany the relocated loop.
* Every other original bulk case keeps its name and body: requested order,
  duplicate/empty/unknown selections, atomic missing/corrupt/unsupported failures,
  intact-source isolation, manifest races, both fallback bounds, mixed Update,
  and all three post-bulk corruption-to-HTTP-409 families. The production-limit
  case still admits **67 objects / 34 Reports**, reads **9,531,123 bytes**, loads
  **34 retained Results** once, and checks original bytes above the unchanged
  64-object limit. Its extra 30 bindings execute no new Card analysis.
* All 18 receipt test bodies and parameter sets are unchanged, including the
  genuine unavailable rollout, missing/same-metadata mutations, owner/manifest/
  limits/inventory invalidation, admission-time mutation and live-source binding.
* Three additional helper cases verify exact duplicate/order handling, rejection
  of contradictory source/evidence metadata and populated stores, and reservation
  cleanup after object-publication or manifest-publication failure.

Passive browser checks wait on an Event set after the real GET handler returns,
before inspecting all archive bytes or taking cleanup consent. Receiving the body
alone does not establish reader completion. No sleep, retry, excluded lock file,
relaxed byte assertion, fabricated Result or cached authority is used.

### Observed work and measurement boundaries

Counters wrap real object reads, typed retained-result loads, admissions and
publication APIs; they preserve execution and return values. Manifest/lock reads,
direct assertion reads, and initial empty-store constructor checks are excluded.
Explicit empty-snapshot work is separately logged (one admission, zero objects).
Genuine executions remain module-scoped: the final run recorded Historical
execution **3.515s**, the existing two Match plus Session executions/candidate
construction **5.986s**, and three receipt executions **3.982s**. These times are
separate from publication/admission/HTTP work, not latency assertions.

| Comparable boundary | Admissions before → after | Indexed visits | Object reads | Object bytes | Retained Result loads |
| --- | ---: | ---: | ---: | ---: | ---: |
| Four-Report construction through final snapshot; existing #318 observation → final #319 run | 5 → 2 | 17 → 7 | 39 → 18 | 47,562,771 → 13,642,061 | 10 → 4 |
| Receipt construction before owner initialization; one-off same-candidate comparison | 3 → 1 | 5 → 0 | 19 → 7 | 9,860,642 → 3,709,862 | 3 → 0 |

The bulk after-work consists of publication **11 reads / 6,866,058 bytes**, then
final admission **7 reads / 6,776,003 bytes / 4 Results**. The separately measured
receipt comparison used the unchanged old fixture loop only in an external
diagnostic, never routine CI. Reservations/manifest publications were **3 → 1**
each, object-publication calls **6 → 4**, construction **5.743 → 3.360s** including
the new empty snapshot. Subsequent owner admission was identical (**1 admission,
4 reads, 3 Results**); Update identical (**4 admissions, 42 reads, 12 Results**);
fresh capture identical (**1 admission, 15 reads, 3 Results**). Final module-run
receipt publication read **3,709,874 bytes**; the 12-byte difference from the
diagnostic belongs to newly executed native values, not a normalized byte claim.

Final mixed consumer publication performs **1 reservation / 9 publications /
1 manifest CAS**, **14 reads / 6,969,962 bytes / 0 typed loads**. Its necessary
controller initialization/capture performs **2 admissions / 47 reads /
34,363,355 bytes / 10 typed loads**. Mixed Update's selected bulk phase remains
**1 admission / 9 reads / 5 Results** in both receipt modes; complete measured
operations retain **4/5 admissions**, **86 reads**, **61,857,914 bytes**, and
**20/25 Results** (normal/fallback), including the test's final evidence snapshot.

The following are **observed HTTP download work only**, excluding construction,
expected-value admission and list GETs, which have separate captured counters:

| Family / mode | Archive objects / Reports | HTTP comparisons | Admissions | Object reads | Bytes | Result loads |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Match, each mode | 3 / 2 | 4 | 12 | 44 | 79,213,364 | 24 |
| Session, each mode | 2 / 1 | 2 | 6 | 16 | 8,249,768 | 6 |
| Historical, normal | 4 / 2 | 4 | 0 | 96 | 4,408,320 | 0 |
| Historical, fallback | 4 / 2 | 4 | 20 | 128 | 4,794,080 | 40 |

The old scalar HTTP loop had no separate work counter. The **derived**, not
remeasured, mixed-archive expectation for the same strict admission counts is
Match **108 indexed visits / 60 Results**, Session **54 / 30**, Historical
fallback **180 / 100**, versus observed **36 / 24**, **12 / 6**, **80 / 40**.
Every complete object traversal now excludes the other families. Warm Historical
receipt handling still checks exact bytes and adds no typed admission.
Existing hosted #318 phase sums remain historical; these local observations do
not establish whole-CI speedup. Necessary full-archive validation remains costly.

### Completed local verification

Development Windows 11 / CPython **3.13.7**, **7,200,000 ms** timeout for every
validation invocation; external evidence parent
`C:\Users\HENNIN~1\AppData\Local\Temp\opencode` (`$E` below). No exclusive module
is affected. Both file-grouped workers exited before explicit Quick.

| Invocation | Result | Elapsed |
| --- | --- | ---: |
| External receipt fixture before/after diagnostic | 1 passed | 55.10s |
| First complete two-module run (`319-affected-a`) | 37 passed, 6 failed | 857.64s |
| Final complete two-module run (`319-affected-b`) | **43 passed; no skips/warnings** | **831.12s** |
| Explicit Quick after final workers exited | **Passed, exit 0** | **3.902s** |

The six initial failures occurred after all native HTTP comparisons passed: the
immediate all-file byte check raced the still-held Windows coordination lock.
The Event synchronization above fixes that lifecycle boundary; all original cases
already passed in the first run. Initial targeted Ruff found two long lines;
the corrected targeted invocation and final Quick Ruff both passed.

```powershell
$E = 'C:\Users\HENNIN~1\AppData\Local\Temp\opencode'
# One-off external fixture comparison, in its own shell:
$env:PYTHONPATH = Join-Path (Get-Location).Path 'tests'
py -3.13 -m pytest "$E\test_319_fixture_cost.py" -q -p no:cacheprovider --basetemp "$E\319-fixture-cost-a" --junitxml "$E\319-fixture-cost-a.xml" -o junit_logging=all -o junit_log_passing_tests=true
# Ordinary development shells, without that PYTHONPATH override:
py -3.13 -m ruff check tests/test_automatic_learning_bulk_read.py tests/test_automatic_learning_delivery_receipt.py tests/learning_archive_fixture_helpers.py
py -3.13 -m pytest tests/test_automatic_learning_bulk_read.py tests/test_automatic_learning_delivery_receipt.py -q -n 2 --dist=loadfile --max-worker-restart=0 --durations=20 -p no:cacheprovider --basetemp "$E\319-affected-b" --junitxml "$E\319-affected-b.xml" -o junit_logging=all -o junit_log_passing_tests=true
function python { & 'C:\Users\Henning-DT\AppData\Local\Programs\Python\Python313\python.exe' @args }
.\scripts\check.ps1 -Mode Quick
git diff --check
```

The initial complete invocation used the identical command with `319-affected-a`
paths. Matching `.log` PowerShell transcripts and both JUnit files retain outcomes;
JUnit includes passing-test captured counters. Quick transcript is
`319-quick-b.log`; stage logs are in `%TEMP%\skatmind-check-fo1kohk2` (Ruff **0.136s**,
schema parity **0.094s**, input examples **2.971s**), source digest
`8b7bef47213064e25a235772d2b544b82079560f2de833d6ae910ee2b4fee44f`.
Only this appended documentation record follows successful tests/Quick.

**Locally validated, exact-commit hosted CI pending.** Product code, limits,
validation policy and accepted #316–#318 evidence are unchanged. No Full,
distribution/UAT build, install, installed acceptance, maintainer UAT-data access,
hosted trigger or publication was performed. This bounded test/docs change needs
no new installed acceptance. Keep **#319 open** for maintainer publication and
the normal exact-commit branch/main `check` and `v1-supported-platform-matrix`
gates; Quick does not certify those gates or authorize closure.

### Issue #319 hosted inventory correction

This follow-up starts on the existing `task/319-learning-test-fixtures` branch at
`7d2dc3bb9c12aa6b8f295cda30ba62292f4e9cff`, with a clean index/worktree.
Authenticated API retrieval verified completed failed run
[`43577425746`](https://github.com/hnnng-w/skatmind/actions/runs/43577425746), Ubuntu
artifact **14109438557** (`regression-ubuntu`) and Windows artifact **14110740624**
(`regression-windows`) against that exact branch/run/commit. Both artifact
`summary.json` files record the same commit and source digest
`49b99a8bd9fa25428ab026a9225e71203711e8c5568d052d332092eed0a7d356`.
The downloaded artifacts, API metadata, full job logs and extracted complete
tracebacks are outside the checkout under `%TEMP%\opencode\319-hosted-43577425746`.
The artifact pytest logs retain only their final 2,000 lines; full authenticated
job-log retrieval recovered the traceback header and worker identity as well.

**Exact failure, on both platforms:**
`tests/test_skatmind_rename.py::test_repository_old_name_inventory_is_exact_and_reviewed`,
in **call**, at line **468**, `assert sorted(actual) == sorted(expected)`.
Ubuntu job **132394686028** ran it on **gw3**; Windows job **132394685976** on **gw1**.
Setup and teardown passed. The complete diffs identify precisely one extra
`hyphenated_identity` occurrence at this document's line **1220**, line SHA-256
`8d0356baa921e4398f3457e09c82b47c289a2b6934dfe5dfb8c86bca67f9de7e`.
The machine-local checkout directory in the diagnostic's `PYTHONPATH` command
introduced the old identity without a reviewed inventory entry. This is the
demonstrated common cause, independently reproduced locally before editing; the
hosted failures do not implicate archive publication or handler synchronization.

The correction changes only that command to resolve `tests` from the current
repository root, preserving its effective value without embedding a machine-local
checkout name. Earlier results/measurements remain intact. The exact original
literal remains in the starting commit and external diagnostic evidence. Neither
the inventory nor its strict test needs an exception or changed assertion.
No test/helper or Product code changes. Genuine fixtures, fresh owners, normal
reservation/CAS/cleanup and final admission, actual Update/fresh receipt, all twenty
original-byte HTTP comparisons, independent Historical bindings, corruption/409
checks, complete byte preservation and the 67-object/34-Report fallback remain
those that passed on both hosted platforms.

#### Executed phases and existing-artifact costs

Structured phase records were checked for matching selected/executed nodes, no
duplicate node/phase reports, and four identical worker collections. There are no
other failed setup/call/teardown records or reported runner/accounting failures.

| Actual phase evidence | Ubuntu | Windows |
| --- | ---: | ---: |
| Complete collection, exit 0 | 12,446 in 21.881s | 12,446 in 22.006s |
| Parallel selected/executed | 12,351 | 12,351 |
| Parallel passed / failed / skipped | 12,345 / 1 / 5 | 12,350 / 1 / 0 |
| Parallel wall time, exit 1 | 5151.588s | 6047.198s |
| Validation entry-point wall time | 5173.525s | 6069.519s |
| Exclusive execution | Not run | Not run |

The five Ubuntu skips are existing Windows-junction capability cases. Each
platform's **95 unexecuted tests** are exactly the four exclusive modules
(6 early-rejection, 27 local Corpus web, 37 unified rejection, 25 Match placement).
Neither exclusive phase passed: it never started after parallel failure. No
exclusive, final accounting or performance sidecar exists in either artifact;
structured JSON phase reports, rather than JUnit, are the hosted runner's evidence.
The API's pytest-step durations are **5174s / 6069s**, and overall run elapsed is
**6188s**. The platform-matrix gate passed; final `check` failed.

Both runs below use CPython **3.13.15**, four workers and four logical/usable CPUs.
The environments match their respective #318 observations: Ubuntu image
`ubuntu24` **20261111.370.1**, Linux **7.0.0-1017-azure**, glibc **2.39**;
Windows image `win25-vs2026` **20261103.298.1**, Server **10.0.26100**.
The following are recomputed **summed test-phase seconds, not job wall time**:

| Platform / complete module | #318 passed | #318 setup / call / teardown; sum | #319 passed | #319 setup / call / teardown; sum |
| --- | ---: | --- | ---: | --- |
| Ubuntu bulk | 16 | 1004.502 / 1575.159 / 1.812; **2581.473** | 25 | 373.894 / 1190.776 / 3.146; **1567.815** |
| Windows bulk | 16 | 797.307 / 1193.426 / 1.657; **1992.390** | 25 | 445.177 / 1418.724 / 2.908; **1866.809** |
| Ubuntu receipt | 18 | 978.141 / 94.764 / 0.004; **1072.909** | 18 | 742.074 / 79.831 / 0.004; **821.910** |
| Windows receipt | 18 | 741.046 / 71.421 / 0.005; **812.473** | 18 | 885.746 / 94.596 / 0.007; **980.349** |

All listed target-module cases passed without skips/failures in both runs. Receipt
has the same 18-case boundary; bulk preserves the original assertions but adds six
download cases and three helper cases. Its new download setup occurs inside test
calls, so setup/call columns are not independently equivalent workloads. These
are complete-module observations including that changed organization. The #318
baseline is run **43489665088**, commit
`81d31e7f53c54b2fdde058bc6d5de272dbe789c7`, with 12,437 collected tests; #319 has
nine more. #318 Windows executed its exclusive phase; #319 did not. Windows
receipt time increased despite lower fixture work counts. Uncontrolled runner
conditions, changed collections and failed/incomplete runs preclude a whole-CI
improvement claim. No new timing-only execution or hosted run was started.

#### Correction validation boundary

The pre-edit single-node check reproduced the exact hosted inventory difference:
**1 expected failure in 23.22s**, development CPython **3.13.7**. Only this document
changes, so the complete affected regression module is `test_skatmind_rename.py`,
which owns the repository-wide documentation inventory. It is nonexclusive; the
two archive modules and shared helper do not change and need no repeated local
execution for this correction. Complete-module validation and explicit subsequent
Quick are recorded below. All validation invocations use **7,200,000 ms** timeouts
and unique external log/basetemp/JUnit paths, with passing-test output retained.

The complete affected module passed **8 tests, no skips/warnings, in 2.88s** using
two file-grouped workers; the one selected module stays on one worker. After both
workers exited, explicit Quick **passed, exit 0, in 3.046s**: Ruff **1.049s**, schema
parity **0.061s**, input examples **1.687s**. Quick stage evidence is under
`%TEMP%\skatmind-check-f4e7iymh`, source digest
`fb53f4818db8c2de8dd1f2af7fca0d2215fce2e76fff433cfad9b013f841d9fa`.
This execution-result paragraph is appended afterward; the final document remains
subject to the same complete-module inventory check and subsequent Quick.

Exact retrieval and validation commands (`$E` is the verified existing external
parent; PowerShell transcripts share each evidence basename):

```powershell
$E = 'C:\Users\HENNIN~1\AppData\Local\Temp\opencode'
gh run download 43577425746 --repo hnnng-w/skatmind --name regression-ubuntu --name regression-windows --dir "$E\319-hosted-43577425746"
py -3.13 "$E\inspect_319_hosted.py"
py -3.13 "$E\analyze_318_reports.py" "$E\319-hosted-43577425746" 7d2dc3bb9c12aa6b8f295cda30ba62292f4e9cff
py -3.13 -m pytest tests/test_skatmind_rename.py::test_repository_old_name_inventory_is_exact_and_reviewed -q -p no:cacheprovider --basetemp "$E\319-ci-inventory-red" --junitxml "$E\319-ci-inventory-red.xml" -o junit_logging=all -o junit_log_passing_tests=true
py -3.13 -m pytest tests/test_skatmind_rename.py -q -n 2 --dist=loadfile --max-worker-restart=0 --durations=20 -p no:cacheprovider --basetemp "$E\319-ci-inventory-affected" --junitxml "$E\319-ci-inventory-affected.xml" -o junit_logging=all -o junit_log_passing_tests=true
function python { & 'C:\Users\Henning-DT\AppData\Local\Programs\Python\Python313\python.exe' @args }
.\scripts\check.ps1 -Mode Quick
```

The read-only inspection script uses `gh api` for run/artifact metadata and full
logs from `repos/hnnng-w/skatmind/actions/jobs/{job_id}/logs`; credentials are never
printed. Final-document verification uses the same complete-module command with
fresh `319-ci-inventory-final` paths, followed by explicit Quick; those external
reports retain its outcome without another change to the inventory-bearing text.

**Locally validated, exact-commit hosted CI pending.** Only
`docs/automatic_learning_store.md` changes, unstaged/uncommitted; ending HEAD is
still `7d2dc3bb9c12aa6b8f295cda30ba62292f4e9cff`. Keep **#319 open** for maintainer
publication and normal exact-commit branch/main gates. No Full, new hosted run,
installed acceptance, UAT build/install or maintainer UAT-data access was performed.
This documentation-only correction requires no new installed acceptance. Accepted
#316–#318 evidence and the complete archive regression guarantees remain intact.
