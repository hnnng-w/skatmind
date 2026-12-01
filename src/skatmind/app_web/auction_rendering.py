"""Ordinary pre-play comparison, shared by Live and saved originals."""

from html import escape

from skatmind.auction_comparison import AuctionComparison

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
    if d.event_terms is not None:
        if d.event_terms.status != "ready":
            context += " · " + translated(locale, "event.status." + d.event_terms.status)
        fee = d.event_terms.next_own_loss_fee_cents
        if fee is not None:
            context += " · " + translated(locale, "auction.next_loss", cents=fee)
        if d.event_terms.participating_pools:
            context += " · " + translated(locale, "auction.pools",
                                          names=", ".join(d.event_terms.participating_pools))
    observed = (
        paragraph(locale, "auction.observed", action=action_name(locale, d.actual))
        if d.actual
        else ""
    )
    conditional = bool(result.conditional_rows)
    if not result.rows and not conditional:
        reason = result.status
        if reason in ("field_facts_missing", "net_unavailable", "passed_posting_unknown"):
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

    def metric(row):
        mean = ordinary_scalar(float(row.expected), ".5g", locale=locale)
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

    def row(r):
        return "<li>" + escape(action_name(locale, r.action)) + " · " + metric(r) + "</li>"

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
            "rollout.marker.tied" if len(result.best) > 1 else "rollout.marker.recommended",
        )
        + "</small><strong>"
        + escape(action_name(locale, leading.action))
        + "</strong></div></div>"
    )
    viable = [
        int(r.action.split(":")[1])
        for r in ranked
        if r.action.startswith("bid:")
        and r.expected >= next(x.expected for x in ranked if x.action == "pass")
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
    body += paragraph(locale, "auction.model")
    if d.unsupported:
        body += paragraph(
            locale,
            "pickup.unsupported",
            contracts=", ".join(action_name(locale, k) for k in d.unsupported),
        )
    if len(result.best) > 1:
        body += paragraph(locale, "pickup.ties", count=len(result.best))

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
