"""Private Match statistics references for current and retained profile calculations."""

from dataclasses import replace

from skatmind.application.contracts import ApplicationExternalDocuments
from skatmind.effective_opponent_policy import EffectiveOpponentPolicySettings
from skatmind.opponent_policy_preset import get_opponent_policy_settings_for_preset

_CONTEXT = ":defender-context-v2"


def match_statistics_reference(match_id: str, revision: int, *, defender_context: bool) -> str:
    reference = f"match:{match_id}:workspace:{revision}:eligible-player-statistics"
    return reference + _CONTEXT if defender_context else reference


def retained_match_statistics(
    current: ApplicationExternalDocuments,
    reference: str | None,
) -> tuple[ApplicationExternalDocuments, bool]:
    """Select the original reader by exact source-bound reference, before validation."""
    expected = current.opponent_statistics_reference
    if reference == expected:
        return current, False
    if expected and expected.endswith(_CONTEXT) and reference == expected.removesuffix(_CONTEXT):
        return replace(current, opponent_statistics_reference=reference), True
    raise ValueError("Retained Match statistics reference changed.")


def original_match_settings(
    settings: EffectiveOpponentPolicySettings,
) -> EffectiveOpponentPolicySettings:
    """Reconstruct pre-context Match metadata only. Match has no explicit overrides."""
    preset = get_opponent_policy_settings_for_preset("cautious_defender")
    responses = dict(settings.immediate_response_policy_by_player or {})
    fields = {}
    for side in settings.role_inapplicable:
        for phase in ("lead", "response"):
            fields[f"{side}_{phase}_source"] = "profile"
            fields[f"{side}_{phase}_policy"] = preset[f"opponent_{phase}_policy"]
        responses[side] = preset["opponent_response_policy"]
    return replace(settings, **fields, role_inapplicable=(),
                   immediate_response_policy_by_player=responses or None)
