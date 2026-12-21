"""Batch receipts describe work; only admitted results establish comparison coverage."""

from html import escape

from .stateful_localization import text, translated
from .task_first_rendering import disclosure, paragraph


def progress_status(locale, state, phase_key, *, assessable, recorded,
                    counts_key="whole_review.progress"):
    refs = state["refs"].values()
    computed = sum(ref[0] == "computed" for ref in refs)
    reused = sum(ref[0] == "reused" for ref in refs)
    return {
        "processed": computed + reused,
        "label": text(locale, phase_key) + " · " + text(
            locale, "batch.processed", count=computed + reused, total=assessable),
        "counts": text(locale, counts_key, total=recorded,
                       computed=computed, reused=reused),
    }


def progress_panel(locale, watch, status, settings):
    # Returned comparisons carry navigation authority the generic projection cannot reproduce.
    polling = f' data-batch-watch="{escape(watch)}"' if watch else ""
    return ('<div class="batch-summary"><p role="status" aria-live="polite"' + polling
            + ' data-unavailable="' + translated(locale, "batch.watch_unavailable")
            + '">' + escape(status["label"]) + '</p><p data-batch-counts>'
            + escape(status["counts"]) + '</p>'
            + paragraph(locale, "whole_review.settings", objective=text(locale, "rollout.objective."
                + settings["objective"]), worlds=settings["requested_worlds"])
            + disclosure(locale, "batch.calculation", paragraph(locale, "batch.budget",
                seconds=settings["wall_clock_timeout_ms"] // 1000, seed=settings["random_seed"]))
            + '</div>')


def comparison_coverage(locale, total, complete, forced, incomplete):
    metrics = (("available", complete), ("forced", forced), ("gaps", total - complete - forced),
               ("incomplete", incomplete))
    return ('<section class="batch-summary"><h3>' + translated(locale, "whole_review.coverage",
            total=total) + '</h3><dl>' + ''.join('<div><dt>' + translated(locale, "batch." + key)
            + f'</dt><dd>{count}</dd></div>' for key, count in metrics) + '</dl></section>')
