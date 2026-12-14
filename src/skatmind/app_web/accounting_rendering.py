"""Bilingual native cost summaries and Session-backed three-game rounds."""

from fractions import Fraction
from html import escape

from skatmind.accounting_state import CentRoundV1
from skatmind.errors import SkatMindError

from .accounting_frontend import (
    _tournament,
    can_start_next_round,
    capture_accounting_page,
    known_declarer,
    ordinary_round,
    tournament_values,
)
from .cent_publication import pending
from .cent_round_context import round_labels, session_tariff
from .event_context_forms import actual_platform
from .event_context_frontend import platform_document
from .event_context_rendering import platform_field
from .translation_catalog import translate_frontend_message_v1 as translate
from .workflow_state import StaleFrontendWorkflowRevisionError


def e(value):
    return escape(str(value), quote=True)


def t(locale, key, **values):
    return e(translate(locale, "accounting." + key, **values))


def money(value):
    if value is None:
        return "?"
    value = Fraction(value)
    if 10**6 % value.denominator == 0:
        sign = "-" if value < 0 else ""
        scaled = abs(value.numerator) * (10**6 // value.denominator)
        whole, tail = divmod(scaled, 10**6)
        return sign + (str(whole) if not tail else f"{whole}.{tail:06d}".rstrip("0"))
    return str(value)


def field(locale, name, value="", *, key=None, required=False):
    return (f'<label>{t(locale, key or name)} <input name="{name}" value="{e(value)}"'
            f' maxlength="500"{" required" if required else ""}></label>')


def select(locale, name, choices, selected="", *, key=None):
    return (f'<label>{t(locale, key or name)} <select name="{name}">'
        + ''.join(f'<option value="{e(value)}"{" selected" if value == selected else ""}>'
                  f'{e(label)}</option>' for value, label in choices) + '</select></label>')


def choices(locale, *keys):
    return [(key, translate(locale, "accounting." + key)) for key in keys]


def form(page, active, family, action, fields, locale, *, label=None):
    return (f'<form method="post" action="/{family}/accounting/{action}" class="form-grid">'
        f'<input type="hidden" name="managed_handle" value="{e(active.handle)}">'
        f'<input type="hidden" name="accounting_selection" value="{page.selection}">'
        + fields + f'<button type="submit">{t(locale, label or action)}</button></form>')


def _costs(page, active, family, locale):
    event = page.event_page
    if event.context is None or not event.context.tournament:
        return ''
    values = tournament_values(page)
    row = _tournament(page, values)
    body = f'<h3>{t(locale, "tournament")}</h3>'
    body += f'<p>{t(locale, "cost_boundary", start=row.rule_from_position,
        through=row.prepared.game_position - 1, before=row.losses_before,
        after=row.prepared.own_losses if row.prepared.status == "ready" else "?")}</p><ul>'
    subtotal = Fraction()
    for component in row.components:
        if component.kind not in ("entry", "table", "earlier_losses", "additional_losses"):
            continue
        value = None if component.value is None else -component.value.value
        if value is not None:
            subtotal += value
        body += f'<li>{t(locale, component.kind)}: {money(value)} EUR</li>'
    body += f'</ul><p>{t(locale, "cost_subtotal", total=money(subtotal))}</p>'
    fields = field(locale, "entry_total", money(Fraction(values["entry_total"]))
                   if values.get("entry_total") else "")
    if actual_platform(platform_document(event), row.prepared.terms) == "euroskat":
        fields += select(locale, "plus_level", [("", translate(locale, "accounting.unknown")),
            *[(str(n), str(n)) for n in range(9)]], values.get("plus_level", ""))
        fields += f'<p>{t(locale, "plus_help")}</p>'
    else:
        fields += field(locale, "table_total", money(Fraction(values["table_total"]))
                        if values.get("table_total") else "")
        body += f'<p>{t(locale, "local_fees_unknown")}</p>'
    return body + form(page, active, family, "save", fields, locale)


def _round_summary(row, locale, label, *, status=None):
    state = t(locale, "round_state." + (status or row.status))
    body = f'<p>{e(label)} · {state}</p>'
    platform = row.context.terms[-1].platform or "unknown"
    body += f'<p>{e(translate(locale, "event.platform." + platform))}</p>'
    boundary = "provider_boundary" if platform == "euroskat" else "local_fees_unknown"
    body += f'<p>{t(locale, boundary)}</p>'
    body += '<table><thead><tr>' + ''.join(f'<th>{t(locale, key)}</th>' for key in (
        "position", "participant", "gross", "fee", "net")) + '</tr></thead><tbody>'
    totals = {player: [Fraction(), Fraction(), Fraction(), True]
              for player in row.context.participant_ids}
    for number in range(1, 4):
        status, rows, origin = row.game(number)
        if rows is None:
            body += f'<tr><td>{number}</td><td colspan="4">{t(locale, status)}</td></tr>'
            for values in totals.values():
                values[3] = False
            continue
        for index, (item, label) in enumerate(zip(rows, row.participant_labels, strict=True)):
            values = totals[item.player_id]
            values[0] += item.gross.value
            if item.fee is not None:
                values[1] += item.fee.value
            if item.net is not None:
                values[2] += item.net.value
            else:
                values[3] = False
            position = f'<td rowspan="3">{number} · {t(locale, origin)}</td>' if index == 0 else ''
            body += (f'<tr>{position}<td>{e(label)}</td>'
                f'<td>{money(item.gross.value)}</td>'
                f'<td>{money(None if item.fee is None else item.fee.value)}</td>'
                f'<td>{money(None if item.net is None else item.net.value)}</td></tr>')
    body += '</tbody></table>'
    for player, label in zip(row.context.participant_ids, row.participant_labels, strict=True):
        gross, fee, net, complete = totals[player]
        body += f'<p>{e(label)}: {t(locale, "round_totals", gross=money(gross),
            fee=money(fee), net=money(net) if complete else "?")}</p>'
    return body


def _tariff(locale, value):
    return select(locale, "cent_tariff", [("", translate(locale, "accounting.choose")),
        ("1/2", "0.5"), *[(s, s) for s in ("1", "2", "3", "5")]], value or "")


def _result_form(page, active, row, number, locale):
    supplied = next((c for c in row.confirmations if c.position == number), None)
    fact = row.recording_fact(number)
    if fact.status in ("settled", "passed") and supplied is None:
        return f'<p>{t(locale, "derived")}</p>'
    if fact.status == "source_conflict":
        return ""
    status = ("passed" if supplied and supplied.status == "passed" else
              "lost" if supplied and supplied.settlement and supplied.settlement < 0 else "won")
    fields = f'<input type="hidden" name="position" value="{number}">'
    options = ("won", "lost", "passed", "derived") if supplied else ("won", "lost", "passed")
    if fact.outcome == "declarer_loss" and fact.status == "unsettled":
        status = "lost"
        options = ("lost", "derived") if supplied else ("lost",)
    fields += select(locale, "game_status", choices(locale, *options), status)
    if known_declarer(row, number) is None:
        declarer = (str(row.context.participant_ids.index(supplied.declarer_id) + 1)
                    if supplied and supplied.declarer_id else "")
        fields += select(locale, "declarer", [("", translate(locale, "accounting.choose")),
            *[(str(i), label) for i, label in enumerate(row.participant_labels, 1)]], declarer)
    value = (abs(supplied.settlement) // (2 if supplied.settlement < 0 else 1)
             if supplied and supplied.settlement else "")
    fields += field(locale, "game_value", value)
    result = form(page, active, "sessions", "game", fields, locale)
    if supplied is not None:
        result = f'<details><summary>{t(locale, "correct_result")}</summary>{result}</details>'
    return result


def _open_forms(page, active, row, number, locale):
    hidden = f'<input type="hidden" name="position" value="{number}">'
    bound = next((b for b in row.context.bindings if b.game_position == number), None)
    body = form(page, active, "sessions", "open", hidden, locale,
                label="open" if bound else "continue_game")
    if bound:
        return body + _result_form(page, active, row, number, locale)
    return body


def _cent(page, active, locale, *, compact):
    row = page.current
    body = f'<h3>{t(locale, "cent")}</h3>'
    document = page.event_page.document
    if type(row) is CentRoundV1:
        preview = ordinary_round(row, page.documents)
        labels, proposed = round_labels(page.journal, locale, next_table=row.table_id)
        summary = _round_summary(preview, locale, labels[row.identity], status=row.status)
        if compact:
            summary = (f'<details><summary>{t(locale, "round_totals_title")}</summary>'
                       + summary + '</details>')
        games = ""
        if row.status == "open":
            for number in range(1, 4):
                # Only the next position is offered until previous games are established.
                if number > 1 and preview.game(number - 1)[0] not in (
                        "settled", "passed"):
                    break
                entry = f'<h4>{t(locale, "game_number", number=number)}</h4>'
                entry += _open_forms(page, active, preview, number, locale)
                if compact and all(b.game_position != number for b in row.context.bindings):
                    body += entry
                else:
                    games += entry
        body += summary + games
        status = "finished" if row.status == "open" else "open"
        if status == "open" or all(preview.game(n)[0] in ("settled", "passed")
                                   for n in range(1, 4)):
            fields = f'<input type="hidden" name="status" value="{status}">'
            body += form(page, active, "sessions", "lifecycle", fields, locale,
                         label="finish_round" if status == "finished" else "reopen_round")
        if row.status != "open":
            rate = session_tariff(page.journal, row.table_id)
            if rate is None:
                body += f'<p>{e(translate(locale, "validation.accounting.session_tariff"))}</p>'
            elif can_start_next_round(row, preview):
                fields = f'<p>{e(proposed)} · {t(locale, "saved_tariff", rate=rate)}</p>'
                fields += platform_field(document, locale, row.context.applicable_terms(3))
                body += form(page, active, "sessions", "next", fields, locale)
    if page.journal.round_heads:
        body += f'<p><a href="/cent#round-history">{t(locale, "history")}</a></p>'
    return body


def render_accounting(app, active, family, locale, *, compact=False):
    try:
        with active.capture.lock if family == "matches" else active.lock:
            page = capture_accounting_page(app, active, family)
        body = f'<section class="panel" id="accounting"><h2>{t(locale, "title")}</h2>'
        body += _costs(page, active, family, locale)
        if family == "sessions":
            body += _cent(page, active, locale, compact=compact)
            if pending(app.managed_home.root) is not None:
                body += ('<p role="status">' + e(translate(locale, "cent.pending"))
                         + ' <a href="/cent">' + e(translate(locale, "cent.recover")) + '</a></p>')
        return body + '</section>'
    except (OSError, ValueError, SkatMindError, StaleFrontendWorkflowRevisionError):
        return (f'<section id="accounting"><h2>{t(locale, "title")}</h2>'
                f'<p role="alert">{t(locale, "unavailable")}</p></section>')
