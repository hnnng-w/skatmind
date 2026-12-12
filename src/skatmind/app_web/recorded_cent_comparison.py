"""Read-only comparison of a completed recorded Cent decision."""

from dataclasses import dataclass
from html import escape

from .compact_card_rendering import compact_recorded_card
from .render_locale import localized_render, message
from .rollout_result_numbers import personal_amount
from .stateful_localization import translated


@dataclass(frozen=True, slots=True)
class RecordedCentComparison:
    basis: str
    recommended: tuple[str, ...]
    recommended_amount: str
    played: str
    played_amount: str


@localized_render
def project_cent_comparison(result, played):
    recommended = tuple(result["tied_best_cards"])
    candidates = {row["card"]: row for row in result["candidates"]}
    return RecordedCentComparison(
        message("rollout.basis." + result["money_basis"]),
        recommended, personal_amount(candidates[recommended[0]]),
        played, personal_amount(candidates[played]),
    )


def _faces(locale, cards):
    return '<span class="cent-faces">' + "".join(
        compact_recorded_card(locale, card, show_code=False) for card in cards) + '</span>'


def render_cent_comparison(locale, comparison):
    rows = []
    for role, cards, amount in (
        ("recommended", comparison.recommended, comparison.recommended_amount),
        ("played", (comparison.played,), comparison.played_amount),
    ):
        rows.append('<tr><th scope="row">' + translated(locale, "rollout.role." + role)
                    + '</th><td>' + _faces(locale, cards) + '</td><td class="cent-amount">'
                    + escape(amount) + '</td></tr>')
    return ('<table class="cent-comparison"><caption>' + escape(comparison.basis)
            + '</caption><tbody>' + "".join(rows) + '</tbody></table>')


def cent_overview_row(locale, decision, comparison, detail_html):
    def card_cell(role, cards):
        return ('<td><span class="cent-mobile-label" aria-hidden="true">'
                + translated(locale, "rollout.role." + role) + '</span>'
                + _faces(locale, cards) + '</td>')

    return ('<tr><th scope="row"><span class="cent-mobile-label" aria-hidden="true">'
            + translated(locale, "whole_review.decision") + ' </span>' + escape(str(decision))
            + '<small class="cent-basis">' + escape(comparison.basis) + '</small></th>'
            + card_cell("played", (comparison.played,)) + '<td class="cent-amount">'
            + escape(comparison.played_amount) + '</td>' + card_cell("recommended",
                comparison.recommended) + '<td class="cent-amount">'
            + escape(comparison.recommended_amount) + '</td><td>' + detail_html + '</td></tr>')
