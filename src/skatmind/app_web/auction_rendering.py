"""Ordinary pre-play comparison, shared by Live and saved originals."""

from html import escape

from skatmind.auction_comparison import AuctionComparison
from skatmind.auction_decision import LIST_POINTS, REFERENCE_POINTS

from .ordinary_result_numbers import ordinary_scalar
from .stateful_localization import text, translated
from .task_first_rendering import disclosure, paragraph


def action_name(locale, key):
    kind, *parts = key.split(":")
    if kind == "pickup":
        return text(locale, "auction.pickup")
    if kind == "hand":
        game, level = parts
        suffix = {
            "schwarz": "schwarz_announced",
            "schneider": "schneider_announced",
            "ouvert": "ouvert",
        }.get(level)
        name = f"{text(locale, 'task.value.' + game)} · {text(locale, 'task.field.hand_game')}"
        return name if suffix is None else name + " · " + text(locale, "task.field." + suffix)
    return " ".join((text(locale, "bidding." + kind), *parts))


def render_auction(locale, result, caption):
    d, count = result.decision, result.common_samples
    list_points = d.objective == LIST_POINTS
    plan = result.plan
    intended = (
        text(locale, "task.value." + plan.game)
        + " · "
        + text(locale, "task.field.hand_game" if plan.hand_game else "auction.pickup")
    )
    seat = ("forehand", "middlehand", "rearhand")[d.seats.index(d.actor)]
    context = escape(caption) + " · " + translated(locale, "creation.seat." + seat)
    if result.score_context:
        points, losses, remaining = result.score_context
        context += " · " + translated(
            locale, "auction.score", points=points, losses=losses, remaining=remaining
        )
    elif d.position is not None:
        context += " · " + translated(locale, "auction.unknown_score", remaining=37 - d.position)
    if d.event_terms is not None and d.event_terms.status != "ready":
        context += " · " + translated(locale, "event.status." + d.event_terms.status)
    observed = (
        paragraph(locale, "auction.observed", action=action_name(locale, d.actual))
        if d.actual
        else ""
    )
    conditional = bool(result.conditional_rows)
    if not result.rows and not conditional:
        reason = result.status
        if reason in ("field_facts_missing", "net_unavailable", "passed_posting_unknown",
                      "score_conflict"):
            message = paragraph(locale, "auction." + reason)
        elif reason in (
            "wall_clock_timeout",
            "transition_budget_exhausted",
            "preparation_budget_exhausted",
            "cancelled",
        ):
            message = paragraph(locale, "rollout.reason." + reason)
        else:
            message = paragraph(locale, "auction.money_gap", reason=reason)
        return (
            message
            + paragraph(locale, "auction.conditional", plan=intended)
            + f"<p>{context}</p>"
            + observed
        )

    def number(value):
        return ordinary_scalar(float(value), ".5g", locale=locale)

    def metric(row):
        mean = number(row.expected)
        if list_points:
            return translated(locale, "auction.expected_points", value=mean)
        unit = (
            "pickup.signed_settlement"
            if conditional or d.objective == "signed_settlement"
            else "pickup.personal_net"
        )
        frequency = ordinary_scalar(100 * row.wins / count, ".3g", locale=locale)
        amount = (translated(locale, "analysis.live.money_gross", amount=mean)
                  if result.money_basis == "gross" else translated(locale, unit, value=mean))
        return (
            amount
            + " · "
            + translated(locale, "pickup.success", percent=frequency, count=count)
        )

    best = result.best

    def row(r):
        label = escape(action_name(locale, r.action))
        if list_points and len(best) > 1 and r.action in best:
            label += " · " + translated(locale, "rollout.marker.tied")
        return "<li>" + label + " · " + metric(r) + "</li>"

    if conditional:
        # With no prize basis, show outcomes in legal-action order without endorsing a move.
        body = paragraph(locale, "auction.field_facts_missing") + f"<p>{context}</p>" + observed
        body += paragraph(locale, "auction.conditional", plan=intended)
        body += disclosure(locale, "auction.points_only",
                           "<ul>" + "".join(map(row, result.conditional_rows)) + "</ul>")
        return body + paragraph(locale, "auction.model")

    ranked = result.ranked
    leading = ranked[0]
    body = (
        '<div class="pickup-row pickup-primary"><div><small>'
        + translated(
            locale,
            "rollout.marker.tied" if len(best) > 1 else "rollout.marker.recommended",
        )
        + "</small><strong>"
        + escape(action_name(locale, leading.action))
        + "</strong></div></div>"
    )
    pass_value = next((result.rank_value(r) for r in ranked if r.action == "pass"), None)
    viable = [
        int(r.action.split(":")[1])
        for r in ranked
        if r.action.startswith("bid:")
        and result.rank_value(r) >= pass_value
    ]
    if leading.action == "pass":
        if "take" in d.turn.actions:
            body += paragraph(locale, "auction.pass_end")
        else:
            key = "auction.pass_defend" if d.turn.value is not None else "auction.pass_plan"
            body += paragraph(locale, key)
    elif viable:
        body += paragraph(locale, "auction.range", high=max(viable))
    else:
        body += paragraph(locale, "auction.plan", plan=action_name(locale, leading.action))
    body += "<p><b>" + metric(leading) + "</b></p><p>" + context + "</p>" + observed
    for gap in result.net_gaps:
        key = "auction." + gap if gap == "passed_posting_unknown" else "accounting." + gap
        body += paragraph(locale, key)
    if d.phase == "bidding":
        body += paragraph(locale, "auction.orientation", plan=intended)
    if list_points:
        body += paragraph(locale, "auction.reference", reference=REFERENCE_POINTS)
        if d.downside_weight is None:
            body += paragraph(locale, "auction.no_adjustment")
        else:
            body += paragraph(locale, "auction.score_risk",
                              downside=number(leading.expected_downside))
            highest_mean = max(ranked, key=lambda r: r.expected)
            if highest_mean.expected > leading.expected:
                body += paragraph(locale, "auction.tradeoff",
                                  action=action_name(locale, highest_mean.action),
                                  mean=number(highest_mean.expected),
                                  downside=number(highest_mean.expected_downside))
        details = paragraph(locale, "auction.calculation", count=count, seed=d.settings.random_seed)
        if d.settings.wall_clock_timeout_ms is not None:
            details += (f"<p>{translated(locale, 'result.technical.timeout')}: "
                        f"{d.settings.wall_clock_timeout_ms}</p>")
        if d.downside_weight is not None:
            details += paragraph(locale, "auction.adjustment", weight=number(d.downside_weight),
                                 preference=number(leading.preference))
        details += paragraph(locale, "auction.model")
        body += disclosure(locale, "analysis.technical", details)
    else:
        body += paragraph(locale, "auction.model")
    if d.unsupported:
        body += paragraph(
            locale,
            "pickup.unsupported",
            contracts=", ".join(action_name(locale, k) for k in d.unsupported),
        )
    if len(best) > 1:
        body += paragraph(locale, "pickup.ties", count=len(best))

    body += "<ul>" + "".join(row(r) for r in ranked[1:3]) + "</ul>"
    if len(ranked) > 3:
        body += disclosure(
            locale, "pickup.alternatives", "<ol>" + "".join(row(r) for r in ranked) + "</ol>"
        )
    return body


def live_auction_panel(locale, live, phase, controls, caption, binding, path):
    if phase in ("missing_auction", "after_decision"):
        return ""
    if phase == "missing_perspective":
        return paragraph(locale, "auction.missing_perspective")
    attempt = live.attempt
    title = "auction.hand_title" if phase == "before_pickup" else "auction.bid_title"
    body = f"<h2>{translated(locale, title)}</h2>"
    output = ""
    if isinstance(live.outcome, AuctionComparison):
        output = render_auction(locale, live.outcome, caption)
    elif live.unavailable:
        output = paragraph(locale, "analysis.live.unavailable")
    elif attempt and attempt.auction:
        output = (
            '<p data-auction-working role="status">'
            + translated(locale, "auction.running")
            + '</p><a class="button-link" href="'
            + path
            + '#auction-help">'
            + translated(locale, "whole_review.refresh")
            + "</a>"
        )
    elif phase not in ("bidding", "before_pickup"):
        output = paragraph(locale, "auction." + phase)
    identity = attempt.presentation_id if attempt and attempt.auction else ""
    return (
        '<section id="auction-help" class="pickup panel" tabindex="-1" data-source="'
        + binding
        + '" data-unavailable="'
        + translated(locale, "pickup.retry")
        + '">'
        + body
        + f'<div data-auction-output="{identity}" aria-live="polite">'
        + output
        + "</div>"
        + "<div data-auction-controls>"
        + controls
        + "</div></section>"
    )
