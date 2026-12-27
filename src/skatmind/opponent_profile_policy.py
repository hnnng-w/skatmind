from skatmind.opponent_policy_preset import (
    apply_opponent_policy_preset,
    validate_opponent_policy_preset,
)
from skatmind.opponent_profile_derivation import derive_opponent_profile
from skatmind.player_profile import PlayerProfile


def automatic_profile_preset(candidate: str | None) -> str | None:
    """Filter the final v1 candidate before role checks, never explicit settings."""
    return candidate if candidate == "cautious_defender" else None


def get_profile_data_confidence(
    profile: PlayerProfile,
) -> str:
    """
    Returns the backward-compatible overall profile confidence level.
    """
    return derive_opponent_profile(profile).confidence["overall"].level


def is_aggressive_profile(
    profile: PlayerProfile,
) -> bool:
    """
    Returns whether a player profile looks aggressive.

    Version-1 indicators:
    - high solo rate
    - high grand rate
    - high hand-game rate
    """
    derivation = derive_opponent_profile(profile)
    return any(
        signal.code != "reliable_defender" and signal.value_threshold_matched
        for signal in derivation.signals
    )


def is_cautious_defender_profile(
    profile: PlayerProfile,
) -> bool:
    """
    Returns whether a player profile looks like a reliable defender.

    Version-1 indicators:
    - enough defender evidence confidence
    - good defender win rate
    - no actionable aggressive signal
    """
    derivation = derive_opponent_profile(profile)
    return (
        derivation.classification == "cautious_defender"
        and derivation.actionable_policy_preset == "cautious_defender"
    )


def choose_opponent_policy_preset_for_profile(
    profile: PlayerProfile,
) -> str:
    """
    Describe the v1 candidate for metadata, without authorizing its use.

    Non-actionable derivation candidates retain the legacy simple_lowest return.
    """
    derivation = derive_opponent_profile(profile)
    preset = derivation.actionable_policy_preset or "simple_lowest"

    validate_opponent_policy_preset(preset)

    return preset


def choose_actionable_profile_policy_preset(
    profile: PlayerProfile,
) -> str | None:
    """
    Chooses a profile-derived preset that is safe to apply to strategy.

    simple_lowest is a neutral informational recommendation here; it must not
    overwrite existing explicit or default policy settings.
    """
    return automatic_profile_preset(derive_opponent_profile(profile).actionable_policy_preset)


def choose_combined_actionable_profile_policy_preset(
    left_profile: PlayerProfile,
    right_profile: PlayerProfile,
) -> str | None:
    """
    Chooses one actionable combined preset from both opponent profiles.
    """
    left_preset = choose_actionable_profile_policy_preset(left_profile)
    right_preset = choose_actionable_profile_policy_preset(right_profile)

    # Only the defensive preset can survive automatic selection.
    return left_preset or right_preset


def choose_combined_profile_policy_preset(
    left_profile: PlayerProfile,
    right_profile: PlayerProfile,
) -> str:
    """
    Chooses one combined opponent policy preset from both opponent profiles.

    Keep the informational simple_lowest fallback for callers expecting a string.
    """
    preset = choose_combined_actionable_profile_policy_preset(
        left_profile=left_profile,
        right_profile=right_profile,
    )

    return preset or "simple_lowest"


def apply_profile_based_policy_preset(
    opponent_policy_settings: dict[str, str],
    left_profile: PlayerProfile,
    right_profile: PlayerProfile,
    use_profile_presets: bool,
) -> dict[str, str]:
    """
    Applies a profile-derived opponent policy preset if enabled.

    If disabled or no actionable profile preset exists, settings are returned
    unchanged.
    """
    if not use_profile_presets:
        return opponent_policy_settings.copy()

    preset = choose_combined_actionable_profile_policy_preset(
        left_profile=left_profile,
        right_profile=right_profile,
    )

    return apply_opponent_policy_preset(
        opponent_policy_settings=opponent_policy_settings,
        preset=preset,
    )


def apply_profile_based_side_policy_preset(
    opponent_policy_settings: dict[str, str],
    profile: PlayerProfile,
    use_profile_presets: bool,
) -> dict[str, str]:
    """
    Applies a non-simple profile-derived policy preset for one opponent side.

    If disabled or the profile produces no actionable preset, settings are
    returned unchanged.
    """
    if not use_profile_presets:
        return opponent_policy_settings.copy()

    preset = choose_actionable_profile_policy_preset(profile)

    if preset is None:
        return opponent_policy_settings.copy()

    return apply_opponent_policy_preset(
        opponent_policy_settings=opponent_policy_settings,
        preset=preset,
    )
