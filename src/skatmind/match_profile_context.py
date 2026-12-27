"""Private Match statistics references for current and retained profile calculations."""

from dataclasses import replace
from enum import Enum

from skatmind.application.contracts import ApplicationExternalDocuments
from skatmind.effective_opponent_policy import EffectiveOpponentPolicySettings
from skatmind.opponent_policy_preset import get_opponent_policy_settings_for_preset

_CONTEXT = ":defender-context-v2"
_EXPLICIT = ":explicit-aggressive-v1"


class PreviousProfileRules(Enum):
    ORIGINAL = "original"
    DEFENDER_CONTEXT = "defender_context"


def match_statistics_reference(
    match_id: str, revision: int, *, candidates: tuple[str | None, ...],
) -> str:
    reference = f"match:{match_id}:workspace:{revision}:eligible-player-statistics"
    if "cautious_defender" in candidates:
        reference += _CONTEXT
    if "aggressive_points" in candidates:
        reference += _EXPLICIT
    return reference


def retained_match_statistics(
    current: ApplicationExternalDocuments,
    reference: str | None,
) -> tuple[ApplicationExternalDocuments, PreviousProfileRules | None]:
    """Select the original reader by exact source-bound reference, before validation."""
    expected = current.opponent_statistics_reference
    if reference == expected:
        return current, None
    if expected is not None:
        # Only components present on the independently rebuilt source can be removed.
        prior = expected.removesuffix(_EXPLICIT)
        if reference == prior:
            rules = PreviousProfileRules.DEFENDER_CONTEXT
        elif reference == prior.removesuffix(_CONTEXT):
            rules = PreviousProfileRules.ORIGINAL
        else:
            raise ValueError("Retained Match statistics reference changed.")
        return replace(current, opponent_statistics_reference=reference), rules
    raise ValueError("Retained Match statistics reference changed.")


def original_match_settings(
    settings: EffectiveOpponentPolicySettings,
    rules: PreviousProfileRules,
    *,
    left: str | None,
    right: str | None,
) -> EffectiveOpponentPolicySettings:
    """Reconstruct retained metadata only. Match has no explicit overrides."""
    excluded = () if rules is PreviousProfileRules.ORIGINAL else settings.role_inapplicable
    responses = dict(settings.immediate_response_policy_by_player or {})
    fields = {}
    for side, candidate in (("left", left), ("right", right)):
        if candidate is None or side in excluded:
            continue
        preset = get_opponent_policy_settings_for_preset(candidate)
        for phase in ("lead", "response"):
            fields[f"{side}_{phase}_source"] = "profile"
            fields[f"{side}_{phase}_policy"] = preset[f"opponent_{phase}_policy"]
        responses[side] = preset["opponent_response_policy"]
    return replace(settings, **fields, role_inapplicable=excluded,
                   immediate_response_policy_by_player=responses or None)
