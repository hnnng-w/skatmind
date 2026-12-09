"""Compact DE/EN native forms and immutable-context inspection, without execution."""

from dataclasses import dataclass
from html import escape

from skatmind.errors import SkatMindError
from skatmind.event_context_sources import recording_players_v1, recording_version_v1

from .event_context_forms import actual_platform
from .event_context_frontend import (
    bound_cent_round,
    capture_event_page,
    checkpoint_review,
    platform_document,
    prepare_event_page,
)
from .stateful_localization import managed_name
from .translation_catalog import translate_frontend_message_v1 as translate
from .workflow_state import StaleFrontendWorkflowRevisionError


def _e(value):
    return escape(str(value), quote=True)


def _text(locale, key, **values):
    return _e(translate(locale, "event." + key, **values))


def _input(locale, name, value="", *, key=None, required=False, kind="text"):
    return (f'<label>{_text(locale, key or name)} <input name="{name}" type="{kind}"'
            f' value="{_e(value)}" maxlength="2000"{" required" if required else ""}></label>')


def _select(locale, name, choices, selected="", *, key=None):
    return (f'<label>{_text(locale, key or name)} <select name="{name}">'
            + "".join(f'<option value="{_e(value)}"{" selected" if value == selected else ""}>'
                      f'{_e(label)}</option>' for value, label in choices) + '</select></label>')


def _form(page, active, family, action, body, locale, *, label=None):
    return (f'<form method="post" action="/{family}/event-context/{action}" class="form-grid">'
            f'<input type="hidden" name="managed_handle" value="{active.handle}">'
            f'<input type="hidden" name="event_selection" value="{page.selection}">'
            + body + f'<button type="submit">{_text(locale, label or action)}</button></form>')


def _amount(value):
    if value is None:
        return ""
    # Ordinary submitted amounts are decimal fractions with at most six places.
    if 10**6 % value.denominator == 0:
        scaled = value.numerator * (10**6 // value.denominator)
        whole, tail = divmod(scaled, 10**6)
        return str(whole) if not tail else f"{whole}.{tail:06d}".rstrip("0")
    return f"{value.numerator}/{value.denominator}"


def suggested_title(app, document, locale):
    source = recording_version_v1(document).source
    fallback = (document.workspace.match_definition.title if source.family == "match" else
                translate(locale, "event.suggested_title", players=", ".join(
                    label for _, label in _players(document))))
    return managed_name(locale, app.frontend_profile.document, source.family + "es"
        if source.family == "match" else "sessions", source.product_id, fallback)[:500].rstrip()


def platform_field(document, locale, terms=None, *, label_key="event.platform"):
    platform = actual_platform(document, terms)
    if platform is not None:
        label = _e(translate(locale, label_key))
        return f'<p>{label}: {_text(locale, "platform." + platform)}</p>'
    return _select(locale, "platform", [("", translate(locale, "event.choose")),
        *[(value, translate(locale, "event.platform." + value))
          for value in ("euroskat", "in_person")]])


def _terms_fields(document, locale, terms=None):
    modes = ("tournament", "tournament_cent")
    body = _select(locale, "event_mode", [(mode, translate(locale, "event.mode." + mode))
        for mode in modes], "tournament" if terms is None else terms.mode)
    return body + platform_field(document, locale, terms, label_key="validation.field.platform")


def _players(document):
    values = (document.workspace.match_definition.participants
              if hasattr(document, "workspace") else document.state.players)
    return tuple((player.player_id, player.player_label or player.player_id) for player in values)


def _selected_field(document, locale):
    _, selected = recording_players_v1(document)
    if selected is None:
        return _select(locale, "selected_player", [("", translate(locale, "event.choose")),
            *[(str(index), label) for index, (_, label) in enumerate(_players(document), 1)]])
    label = dict(_players(document))[selected]
    return f'<p>{_text(locale, "participant", player=label)}</p>'


def _attach_forms(app, active, family, page, locale):
    if family != "sessions" or not page.journal.heads:
        return ""
    body = f'<details><summary>{_text(locale, "attach_title")}</summary>'
    for event in page.journal.heads:
        if page.context is not None and event.event_id != page.context.event_id:
            continue
        choice = prepare_event_page(app, active, family, page.journal, page.document,
            event_id=event.event_id, documents=page.documents if event == page.context else None)
        labels = {}
        for _, document in choice.documents:
            binding = event.binding(recording_version_v1(document).source)
            if binding is not None:
                labels.update({binding.player(player): label
                               for player, label in _players(document)})
        fields = (f'<p>{_e(event.event_name)}</p>'
                  f'<input type="hidden" name="event_choice" value="{_e(event.event_id)}">')
        existing = event.binding(recording_version_v1(page.document).source)
        game = "" if existing is None else existing.game_position
        fields += _input(locale, "game_position", game, required=True, kind="number")
        fields += _selected_field(page.document, locale)
        for index, (player, label) in enumerate(_players(page.document), 1):
            mapped = existing.player(player) if existing is not None else player
            if mapped in event.participant_ids:
                continue
            selected = (str(event.participant_ids.index(mapped) + 1)
                        if mapped in event.participant_ids else "")
            choices = [("", translate(locale, "event.choose")), *[(str(number), labels.get(identity,
                translate(locale, "event.player_number", number=number)))
                for number, identity in enumerate(event.participant_ids, 1)]]
            fields += f'<p>{_e(label)}</p>' + _select(locale, f"map_{index}", choices, selected,
                                                                   key="maps_to")
        body += _form(choice, active, family, "attach", fields, locale)
    return body + '</details>'


def _historical_projection(value, locale):
    body = f'<p>{_text(locale, "status." + value.status)}</p>'
    if value.personal_points is not None:
        if value.game_position == 37:
            body += f'<p>{_text(locale, "final_projection", through=value.established_through,
                points=value.personal_points, losses=value.own_losses)}</p>'
        else:
            body += f'<p>{_text(locale, "projection", game=value.game_position,
                through=value.established_through, points=value.personal_points,
                losses=value.own_losses,
                remaining=value.remaining_including_current)}</p>'
    if value.checkpoint is not None:
        body += f'<p>{_text(locale, "anchor", through=value.checkpoint.through_position,
            points=value.checkpoint.personal_points, losses=value.checkpoint.own_losses)}</p>'
    if value.unresolved:
        body += '<ul>' + ''.join(f'<li>{_text(locale, "gap", position=row.fact.position,
            state=translate(locale, "event.position." + row.fact.status))}</li>'
            for row in value.unresolved) + '</ul>'
    for item in value.disagreements:
        body += f'<p>{_text(locale, "disagreement", through=item.checkpoint.through_position,
            supplied=item.checkpoint.personal_points, supplied_losses=item.checkpoint.own_losses,
            derived=item.derived_points, derived_losses=item.derived_losses)}</p>'
        if value.acknowledges(item):
            body += f'<p>{_text(locale, "acknowledged")}</p>'
    return body


def _points(value):
    return f"{value:+d}".replace("-", "−") if value else "0"


def _score(value, player, locale):
    boundary = (_text(locale, "list_end") if value.game_position == 37 else
                _text(locale, "before_game", game=value.game_position))
    body = f'<p><strong>{_e(player)}</strong> · {boundary}</p>'
    if value.status not in ("ready", "incomplete", "conflict"):
        return body + f'<p>{_text(locale, "status." + value.status)}</p>'
    if value.established_through < value.game_position - 1:
        label = _text(locale, "partial_score", through=value.established_through)
        body += f'<p><strong>{label}</strong></p>'
    if value.unresolved:
        first = value.unresolved[0].fact
        conflict = next((row.fact for row in value.unresolved
                         if row.fact.status == "source_conflict"), None)
        facts = (first, conflict) if conflict and conflict != first else (first,)
        for fact in facts:
            body += f'<p>{_text(locale, "gap", position=fact.position,
                                state=translate(locale, "event.position." + fact.status))}</p>'
    metrics = []
    if value.status != "conflict":
        metrics.extend((("personal_points", _points(value.personal_points)),
                        ("own_losses", value.own_losses)))
    metrics.append(("remaining", value.remaining_including_current))
    return body + '<dl class="score-values">' + ''.join(
        f'<div><dt>{_text(locale, key)}</dt><dd>{number}</dd></div>'
        for key, number in metrics) + '</dl>'


def _comparisons(page, active, family, locale):
    body = ""
    for checkpoint in page.context.checkpoints:
        through = checkpoint.through_position
        review = checkpoint_review(page, through)
        if review is None:
            continue
        item = next((d for d in review.disagreements if d.checkpoint == checkpoint), None)
        if item is None:
            continue
        body += (f'<table class="score-comparison"><caption>'
                 f'{_text(locale, "conflict", through=through)}</caption><thead><tr>')
        for key in ("basis", "personal_points", "own_losses"):
            body += f'<th scope="col">{_text(locale, key)}</th>'
        body += '</tr></thead><tbody>'
        rows = (("confirmed", checkpoint.personal_points, checkpoint.own_losses),
                ("recorded", item.derived_points, item.derived_losses))
        for key, points, losses in rows:
            body += (f'<tr><th scope="row">{_text(locale, key)}</th>'
                     f'<td>{_points(points)}</td><td>{losses}</td></tr>')
        body += '</tbody></table>'
        if review.acknowledges(item):
            body += f'<p>{_text(locale, "acknowledged")}</p>'
        else:
            fields = (f'<input type="hidden" name="through_position" value="{through}">'
                      '<input type="hidden" name="disagreement"'
                      f' value="{review.disagreement_identity(item)}">')
            body += _form(page, active, family, "reconfirm", fields, locale)
    return body


def _score_editor(page, active, family, locale):
    value = page.prepared
    checkpoints = page.context.checkpoints
    partial = bool(value.unresolved)
    checkpoint = value.checkpoint if len(checkpoints) == 1 and not partial else None
    through = checkpoint.through_position if checkpoint else value.game_position - 1
    if not checkpoint and any(c.through_position == through for c in checkpoints):
        through = ""
    fields = _input(locale, "through_position", through, required=True, kind="number")
    for name in ("personal_points", "own_losses"):
        fields += _input(locale, name, getattr(checkpoint, name) if checkpoint else "",
                         required=True, kind="number")
    body = _form(page, active, family, "checkpoint", fields, locale)
    for saved in checkpoints:
        position = saved.through_position
        boundary = f'<input type="hidden" name="through_position" value="{position}">'
        remove = _form(page, active, family, "remove", boundary, locale)
        if saved == checkpoint:
            body += f'<p>{_text(locale, "through_position")}: {position}</p>' + remove
        else:
            label = _text(locale, "score_choice", game=position,
                          points=_points(saved.personal_points), losses=saved.own_losses)
            fields = boundary + ''.join(_input(locale, name, getattr(saved, name),
                required=True, kind="number") for name in ("personal_points", "own_losses"))
            body += (f'<details><summary>{label}</summary>'
                     + _form(page, active, family, "checkpoint", fields, locale)
                     + remove + '</details>')
    return (f'<details{" open" if partial else ""}><summary>{_text(locale, "correct_score")}'
            f'</summary>{body}</details>')


def _tournament_details(app, page, active, family, locale):
    if page.context is None:
        fields = _selected_field(page.document, locale)
        fields += _input(locale, "title", suggested_title(app, page.document, locale),
                         key="editable_title", required=True)
        fields += _terms_fields(page.document, locale)
        body = _form(page, active, family, "create", fields, locale)
    else:
        fields = _input(locale, "title", page.context.event_name,
                        key="editable_title", required=True)
        fields += _terms_fields(platform_document(page), locale, page.prepared.terms)
        body = _form(page, active, family, "terms", fields, locale, label="checkpoint")
    body += _attach_forms(app, active, family, page, locale)
    return ('<details class="advanced-settings event-details">'
            f'<summary>{_text(locale, "terms")}</summary>'
            f'<div id="tournament-details" tabindex="-1">{body}</div></details>')


def _archive(page, active, family, locale):
    body = _form(page, active, family, "freeze", _input(locale, "decision_index",
                 required=True, kind="number"), locale)
    source = recording_version_v1(page.document).source
    current_sources = {recording_version_v1(document) for _, document in page.documents}
    for value in page.journal.preparations:
        if value.target_key != source or value.decision_index is None:
            continue
        label = _text(locale, "frozen_item", revision=value.context_revision,
                      game=value.game_position, decision=value.decision_index)
        body += f'<details><summary>{label}</summary><p>{_text(locale, "frozen_historical")}</p>'
        if (value.context_fingerprint != page.context.fingerprint
                or value.target_source not in current_sources
                or any(ref not in current_sources for row in value.basis for ref in row.sources)):
            body += f'<p>{_text(locale, "frozen_stale")}</p>'
        body += _historical_projection(value, locale) + '</details>'
    return (f'<details class="event-details"><summary>{_text(locale, "frozen")}</summary>'
            f'<div id="event-archive" tabindex="-1">{body}</div></details>')


@dataclass(frozen=True)
class EventPanels:
    score: str = ""
    tournament_details: str = ""
    archive: str = ""


def render_event_context(app, active, family, locale):
    heading = (f'<section class="panel event-score" id="event-context" tabindex="-1">'
               f'<h2>{_text(locale, "title")}</h2>')
    try:
        with active.capture.lock if family == "matches" else active.lock:
            page = capture_event_page(app, active, family)
            if bound_cent_round(app, page):
                return EventPanels()
            details = _tournament_details(app, page, active, family, locale)
            if page.context is None:
                location = (f"/matches/position/{active.selected_position}" if family == "matches"
                            else "/sessions/current")
                return EventPanels(heading + f'<p><a href="{location}#tournament-details">'
                                   f'{_text(locale, "create")}</a></p></section>', details)
            bound = page.context.binding(page.prepared.target_key)
            player = dict(_players(page.document))[bound.source_selected_player_id]
            body = _score(page.prepared, player, locale)
            if page.context.tournament:
                body += _comparisons(page, active, family, locale)
                if family == "matches" and page.prepared.game_position == 36:
                    body += (f'<details><summary>{_text(locale, "list_end")}</summary>'
                             + _score(checkpoint_review(page, 36), player, locale) + '</details>')
                body += _score_editor(page, active, family, locale)
            return EventPanels(heading + body + '</section>', details,
                               _archive(page, active, family, locale))
    except (OSError, ValueError, SkatMindError, StaleFrontendWorkflowRevisionError):
        message = _text(locale, "unavailable")
        return EventPanels(heading + f'<p role="alert">{message}</p></section>')
