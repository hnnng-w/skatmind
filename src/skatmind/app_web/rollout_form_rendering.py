"""Shared native basic/supplement fields and closed technical rollout controls."""

from html import escape

from skatmind.recorded_cent import CENT_OBJECTIVE

from .analysis_controls import effort_fields, mode_fields
from .stateful_localization import translated
from .task_first_rendering import disclosure, paragraph, select_field


def rollout_basic_fields(locale, settings, missing, supplied, *,
                         help_prefix="recorded", cent=False):
    objectives = ("complete_settlement", "played_game_goal")
    if cent:
        objectives = (CENT_OBJECTIVE, *objectives)
    basic = '<div class="recorded-field">' + select_field(
        locale, "objective", "rollout.objective", (
        (value, translated(locale, ("rollout.objective." if cent else "rollout.option.") + value))
        for value in objectives), settings["objective"],
        described_by=None if cent else f"{help_prefix}-objective-help")
    basic += '<!-- validation-messages:objective --></div>'
    for name in missing:
        help_ids = f"{help_prefix}-settlement-help" + (
            f" {help_prefix}-matadors-help" if name == "matadors" else "")
        description = "" if cent else f'aria-describedby="{help_ids}" '
        basic += ('<div class="recorded-field rollout-settlement-inputs"><label>'
            + translated(locale, "rollout.analysis_" + name)
            + ' <input type="text" inputmode="numeric" maxlength="21" '
            + f'name="analysis_{name}" {description}'
            + f'value="{escape(str(supplied.get(name, "")))}"></label>'
            + f'<!-- validation-messages:analysis_{name} --></div>')
    return basic + '<div class="recorded-field">' + effort_fields(locale, settings,
                                                                  compact=True) + '</div>'


def rollout_technical_fields(locale, settings):
    advanced = (paragraph(locale, "analysis.effort.help")
                + paragraph(locale, "analysis.effort.decisions")
                + mode_fields(locale, settings) + '<div class="recorded-technical-fields">')
    for name, key, maximum in (("requested_worlds", "rollout.worlds", 1000),
                               ("random_seed", "rollout.seed", 2**64 - 1)):
        advanced += (f'<div class="recorded-field"><label>{translated(locale, key)} '
            '<input type="number" '
            f'name="{name}" min="{1 if name == "requested_worlds" else 0}" '
            f'max="{maximum}" step="1" required value="{escape(str(settings[name]))}"></label>'
            f'<!-- validation-messages:{name} --></div>')
    advanced += '<p>' + translated(locale, "analysis.rollout_timeout",
        timeout=settings.get("wall_clock_timeout_ms", 30000),
        preparation=settings.get("max_preparation_work", 100000),
        transitions=settings.get("max_card_transitions", 300000)) + '</p>'
    advanced = disclosure(locale, "analysis.technical", advanced + '</div>')
    return advanced.replace('</summary>', ' <span class="recorded-technical-error">'
        + translated(locale, "rollout.technical_invalid") + '</span></summary>', 1)
