"""Ordinary pre-play comparison, shared by Live and saved originals."""

from html import escape

from skatmind.auction_comparison import AuctionComparison
from skatmind.auction_decision import LIST_POINTS, REFERENCE_POINTS

from .live_hand_draft import owner_id
from .ordinary_result_numbers import ordinary_scalar
from .stateful_localization import text, translated
from .task_first_rendering import disclosure, form, hidden, paragraph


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


def _unavailable(locale, reason):
    if reason in ("field_facts_missing", "net_unavailable", "passed_posting_unknown",
                  "score_conflict"):
        return paragraph(locale, "auction." + reason)
    if reason in ("wall_clock_timeout", "transition_budget_exhausted",
                  "preparation_budget_exhausted", "cancelled"):
        return paragraph(locale, "rollout.reason." + reason)
    return paragraph(locale, "auction.money_gap", reason=reason)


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
        return (
            _unavailable(locale, result.status)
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


def render_bidding_score(locale, score, status, *, position, player):
    unknown = text(locale, "task.unknown")
    points, losses, remaining = score if score is not None else (unknown, unknown, 37 - position)
    body = (f'<div class="bid-score"><p>{translated(locale, "bidding.match", number=position)}'
            + '<br>' + translated(locale, "bidding.standing", player=player) + '</p><dl>')
    for label, value in (("list_points", points), ("losses", losses), ("remaining", remaining)):
        body += (f'<div><dt>{translated(locale, "bidding." + label)}</dt>'
                 f'<dd>{escape(str(value))}</dd></div>')
    body += '</dl>'
    if status not in (None, "ready"):
        key = "bidding.score_" if status in ("incomplete", "conflict") else "event.status."
        body += paragraph(locale, key + status)
    return body + '</div>'


def _live_bid_result(locale, result):
    """Split only the current-turn comparison. Retained originals use render_auction."""
    d = result.decision
    samples = paragraph(locale, "bidding.samples", count=result.common_samples,
                        total=d.settings.requested_worlds)
    if not result.rows:
        if result.conditional_rows:
            return samples + render_auction(locale, result, ""), ""
        return _unavailable(locale, result.status) + samples, ""

    def number(value):
        return ordinary_scalar(float(value), ".5g", locale=locale)

    def action(key):
        kind, _, value = key.partition(":")
        if kind in {"bid", "hold"}:
            label = "bidding.commit" if kind == "bid" else "bidding.accept"
            return text(locale, label, value=value)
        return action_name(locale, key)

    ranked = result.ranked
    leading = ranked[0]
    best = result.best
    list_points = d.objective == LIST_POINTS
    mean_label = ("bidding.points" if list_points else "bidding.settlement" if not d.cent else
                  "bidding.gross" if result.money_basis == "gross" else "bidding.net")
    second_label = "bidding.downside" if list_points else "bidding.won"

    def mean(row):
        if list_points:
            return ordinary_scalar(float(row.expected), "+.2f" if row.expected > 0 else ".2f",
                                   locale=locale)
        return number(row.expected)

    summary = ('<div class="bid-recommendation"><div>'
               f'<span>{translated(locale, "bidding.recommend")}</span>'
               f'<strong>{escape(action(best[0]))}</strong>')
    if len(best) > 1:
        tied = " · ".join(k.partition(":")[2] if k.startswith("bid:") else action(k)
                          for k in best[1:])
        summary += f'<small>{translated(locale, "bidding.tied", actions=tied)}</small>'
    summary += (f'</div><div><span>{translated(locale, mean_label)}</span>'
                f'<strong>{mean(leading)}</strong></div>{samples}</div>')
    for gap in result.net_gaps:
        prefix = "auction." if gap == "passed_posting_unknown" else "accounting."
        summary += paragraph(locale, prefix + gap)

    # Share a row only when both displayed quantities agree exactly, not just the rank.
    peers = [r for r in ranked if list_points and leading.action.startswith("bid:")
             and r.action.startswith("bid:") and r.expected == leading.expected
             and r.expected_downside == leading.expected_downside]

    def table(rows, *, group=False):
        body = '<table class="bid-comparison"><thead><tr>' + ''.join(
            f'<th scope="col">{translated(locale, key)}</th>'
            for key in ("bidding.option", mean_label, second_label)) + '</tr></thead><tbody>'
        for row in rows:
            second = (ordinary_scalar(float(row.expected_downside), ".2f", locale=locale)
                      if list_points
                      else number(100 * row.wins / result.common_samples))
            label = action(row.action)
            if group and row == leading and len(peers) > 1:
                label = text(locale, "bidding.commit", value=" / ".join(
                    r.action.partition(":")[2] for r in peers))
            body += (f'<tr><th scope="row">{escape(label)}</th>'
                     f'<td>{mean(row)}</td><td>{second}</td></tr>')
        return body + '</tbody></table>'

    passed = next(r for r in ranked if r.action == "pass")
    visible = [leading, passed] if leading != passed else ranked[:2]
    comparison = table(visible, group=True)
    other = [r for r in ranked if r not in visible and r not in peers]
    if other:
        comparison += disclosure(locale, "bidding.alternatives", table(other))
    viable = [int(r.action.split(":")[1]) for r in ranked if r.action.startswith("bid:")
              and result.rank_value(r) >= result.rank_value(passed)]
    details = paragraph(locale, "bidding.boundary", value=max(viable)) if viable else ""
    if list_points:
        details += paragraph(locale, "auction.reference", reference=REFERENCE_POINTS)
        details += paragraph(locale, "auction.calculation", count=result.common_samples,
                             seed=d.settings.random_seed)
        if d.downside_weight is not None:
            details += paragraph(locale, "auction.adjustment", weight=number(d.downside_weight),
                                 preference=number(leading.preference))
        else:
            details += paragraph(locale, "auction.no_adjustment")
    plan = text(locale, "task.value." + result.plan.game) + " · " + text(
        locale, "task.field.hand_game" if result.plan.hand_game else "auction.pickup")
    details += paragraph(locale, "auction.orientation", plan=plan)
    details += paragraph(locale, "auction.model")
    return summary, comparison + disclosure(locale, "bidding.calculation", details)


def _hand_button(locale, owner, action, label):
    return (f'<button type="submit" class="secondary" form="{owner}" name="hand_action"'
            f' value="{escape(action, quote=True)}" formnovalidate>'
            + translated(locale, label) + '</button>')


def _live_hand_result(locale, result, owner, attempt):
    d = result.decision
    samples = paragraph(locale, "bidding.samples", count=result.common_samples,
                        total=d.settings.requested_worlds)
    if result.status != "complete" or not result.rows:
        return _unavailable(locale, result.status) + samples, ""
    points = d.objective == LIST_POINTS
    metric = ("bidding.points" if points else "hand.settlement" if not d.cent else
              "bidding.gross" if result.money_basis == "gross" else "bidding.net")
    ranked = result.ranked
    best = result.best
    pick = next(r for r in ranked if r.action == "pickup")
    hand = next(r for r in ranked if r.action != "pickup")

    def value(r):
        return ordinary_scalar(float(r.expected), "+.2f" if points and r.expected > 0 else
                               ".2f" if points else ".6g", locale=locale)

    def adopt(action):
        return (_hand_button(locale, owner, "adopt." + attempt + "." +
                             action.removeprefix("hand:").replace(":", "."), "hand.use")
                if action.startswith("hand:") else "")

    summary = ('<div class="bid-recommendation"><div><span>'
               + translated(locale, "bidding.recommend") + '</span><strong>'
               + escape(action_name(locale, best[0])) + '</strong>')
    if len(best) > 1:
        summary += '<small>' + translated(locale, "bidding.tied", actions=" · ".join(
            action_name(locale, action) for action in best[1:])) + '</small>'
    summary += ('</div><div><span>' + translated(locale, metric) + '</span><strong>'
                + value(ranked[0]) + '</strong></div>' + samples + adopt(best[0]) + '</div>')
    for gap in result.net_gaps:
        prefix = "auction." if gap == "passed_posting_unknown" else "accounting."
        summary += paragraph(locale, prefix + gap)
    if d.unsupported:
        summary += paragraph(locale, "pickup.unsupported", contracts=", ".join(
            action_name(locale, k) for k in d.unsupported))

    def table(rows):
        body = '<table class="bid-comparison"><thead><tr>' + ''.join(
            '<th scope="col">' + translated(locale, k).replace("/", "/<wbr>") + '</th>' for k in
            ("bidding.option", metric, "bidding.downside" if points else "bidding.won"))
        body += '</tr></thead><tbody>'
        for r in rows:
            secondary = (float(r.expected_downside) if points else
                         100 * r.wins / result.common_samples)
            button = adopt(r.action) if r.action != best[0] else ""
            body += ('<tr><th scope="row">' + escape(action_name(locale, r.action))
                     + button + '</th><td>' + value(r) + '</td><td>'
                     + ordinary_scalar(secondary, ".2f", locale=locale) + '</td></tr>')
        return body + '</tbody></table>'

    visible = (pick, hand) if ranked[0] == pick else (hand, pick)
    comparison = table(visible) + disclosure(locale, "hand.more",
        table(r for r in ranked if r not in visible))
    details = paragraph(locale, "hand.model", seed=d.settings.random_seed)
    if points:
        details += paragraph(locale, "auction.reference", reference=REFERENCE_POINTS)
        if d.downside_weight is None:
            details += paragraph(locale, "auction.no_adjustment")
        else:
            details += paragraph(locale, "auction.adjustment",
                weight=ordinary_scalar(float(d.downside_weight), ".5g", locale=locale),
                preference=ordinary_scalar(float(ranked[0].preference), ".5g", locale=locale))
            highest_mean = max(ranked, key=lambda row: row.expected)
            if highest_mean.expected > ranked[0].expected:
                details += paragraph(locale, "auction.tradeoff",
                    action=action_name(locale, highest_mean.action), mean=value(highest_mean),
                    downside=ordinary_scalar(float(highest_mean.expected_downside), ".2f",
                                             locale=locale))
    return summary, comparison + disclosure(locale, "bidding.calculation", details)


def winner_panel(locale, *, live, turn, caption, player, view, handle, pickup_selection,
                 session, editor, draft, controls, path, missing_hand, score=""):
    owner = owner_id(session)
    attempt = live.attempt
    identity = attempt.presentation_id if attempt and attempt.auction else ""
    title = "hand.declaration" if draft else "auction.hand_title"
    header = (f'<h2 id="winner-heading">{translated(locale, title)}</h2><p class="bid-prefix">'
              + escape(caption) + '<br>'
              + translated(locale, "task.session.declarer", player=player)
              + ' · ' + translated(locale, "hand.minimum" if turn.value is None else
                                   "bidding.final", value=turn.effective_value) + '</p>')
    output = comparison = ""
    if isinstance(live.outcome, AuctionComparison) and identity:
        output, comparison = _live_hand_result(locale, live.outcome, owner, identity)
    elif missing_hand or live.unavailable:
        key = "hand.missing_session" if session else "hand.missing"
        output = paragraph(locale, key if missing_hand else "analysis.live.unavailable")
    elif identity:
        refresh = (_hand_button(locale, owner, "progress." + identity, "whole_review.refresh")
                   if draft else
                   f'<a class="button-link" href="{path}#auction-help">'
                   + translated(locale, "whole_review.refresh") + '</a>')
        output = ('<p data-auction-working role="status">' + translated(locale, "hand.running")
                  + '</p>' + refresh)
    pickup = form(locale, "/sessions/command" if session else "/matches/api/v1/operation",
                  hidden("managed_handle", handle) + hidden("selection", pickup_selection)
                  + hidden("pickup_form", "pickup") + hidden("pickup_progress", "show"),
                  "hand.pickup", primary=True)
    choice = _hand_button(locale, owner, "open", "hand.prepare") + pickup
    recorder = ('<div class="hand-recorder" id="hand-draft" tabindex="-1"><h3>'
                + translated(locale, "hand.edit" if draft else "hand.choice") + '</h3>'
                + ('' if draft else '<div class="hand-paths">' + choice + '</div>')
                + ('<div>' if draft else '<div hidden>') + editor + '</div>'
                + (_hand_button(locale, owner, "back", "hand.back") if draft else "") + '</div>')
    open_marker = f' data-open-hand="{owner}"' if draft else ''
    return (f'<section id="auction-help" class="pickup panel live-bidding live-winner"'
            f' tabindex="-1" data-hand-owner="{owner}"{open_marker} data-source="{view}"'
            ' data-unavailable="'
            + translated(locale, "pickup.retry") + '">' + header + '<div data-auction-controls>'
            + score + '<div class="bid-tools">' + controls + '</div></div>'
            + f'<div data-auction-output="{identity}" aria-live="polite">' + output + '</div>'
            + recorder + f'<div data-auction-comparison="{identity}">' + comparison
            + '</div></section>')


def live_auction_panel(locale, live, phase, controls, caption, binding, path, *, recorder=None,
                       draft_token=None, score=""):
    if phase in ("missing_auction", "after_decision"):
        return ""
    if phase == "missing_perspective":
        return paragraph(locale, "auction.missing_perspective") + "".join(recorder or ())
    attempt = live.attempt
    title = "auction.hand_title" if phase == "before_pickup" else "auction.bid_title"
    body = f"<h2>{translated(locale, title)}</h2>"
    output = ""
    comparison = ""
    if isinstance(live.outcome, AuctionComparison):
        if recorder and phase == "bidding":
            output, comparison = _live_bid_result(locale, live.outcome)
        else:
            output = render_auction(locale, live.outcome, caption)
    elif live.unavailable:
        output = paragraph(locale, "analysis.live.unavailable")
    elif attempt and attempt.auction:
        output = (
            '<p data-auction-working role="status">'
            + translated(locale, "auction.running")
            + '</p><a class="button-link" data-auction-refresh href="'
            + path + (f"?_bid_draft={draft_token}" if draft_token else "")
            + '#auction-help">'
            + translated(locale, "whole_review.refresh")
            + "</a>"
        )
    elif phase not in ("bidding", "before_pickup"):
        output = paragraph(locale, "auction." + phase)
    identity = attempt.presentation_id if attempt and attempt.auction else ""
    if recorder:
        # A verified Start/Effort/Stop response also refreshes this turn's score:
        # the bound event checkpoint may have changed since the page was opened.
        controls = score + '<div class="bid-tools">' + controls + '</div>'
    controls = '<div data-auction-controls>' + controls + '</div>'
    style = "pickup panel live-bidding" if recorder else "pickup panel"
    return (
        f'<section id="auction-help" class="{style}" tabindex="-1" data-source="'
        + binding
        + '" data-unavailable="'
        + translated(locale, "pickup.retry")
        + '">'
        + body
        + (controls + recorder[0] if recorder else "")
        + f'<div data-auction-output="{identity}" aria-live="polite">'
        + output
        + "</div>"
        + (recorder[1] if recorder else "")
        + f'<div data-auction-comparison="{identity}">{comparison}</div>'
        + ("" if recorder else controls)
        + "</section>"
    )
