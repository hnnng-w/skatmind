from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .contracts import BrowserSafeApplicationStateV1, ManagedHomeV1
from .form_state import ProcessLocalFrontendFeedbackStateV1
from .frontend_profile_state import (
    FrontendProfileStateV1,
    build_frontend_profile_state_v1,
)
from .language_context import LanguageContextV1
from .player_seat_setup import SeatSetupV1
from .settings_forms import SettingsEditorV1
from .state import build_browser_safe_application_state_v1
from .workflow_state import ProcessLocalFrontendWorkflowStateV1

if TYPE_CHECKING:
    from .pickup_review import RecordedPickupOperation
    from .recording_deletion import RecordingDeletionState
    from .saved_match_analyses import SavedMatchAnalyses
    from .stateful_context import ManagedStatefulContextV1


def _new_recording_deletion_state() -> RecordingDeletionState:
    from .recording_deletion import RecordingDeletionState
    return RecordingDeletionState()


def _new_saved_match_analyses() -> SavedMatchAnalyses:
    from .saved_match_analyses import SavedMatchAnalyses
    return SavedMatchAnalyses()


def _new_automatic_learning_ui():
    from .automatic_learning_controller import AutomaticLearningController
    return AutomaticLearningController()


def _new_historical_reviews():
    from .historical_review_retention import HistoricalReviewOwner
    return HistoricalReviewOwner()


def _new_whole_review():
    from .whole_match_job import Controller
    return Controller()


@dataclass(slots=True)
class AppWebContextV1:
    """Process-local private context for one managed application home."""

    managed_home: ManagedHomeV1
    browser_state: BrowserSafeApplicationStateV1
    managed_stateful: ManagedStatefulContextV1 = field(repr=False)
    frontend_profile: FrontendProfileStateV1 = field(repr=False)
    analyze_state: ProcessLocalFrontendWorkflowStateV1 = field(
        default_factory=ProcessLocalFrontendWorkflowStateV1,
        repr=False,
    )
    review_state: ProcessLocalFrontendWorkflowStateV1 = field(
        default_factory=ProcessLocalFrontendWorkflowStateV1,
        repr=False,
    )
    form_feedback: ProcessLocalFrontendFeedbackStateV1 = field(
        default_factory=ProcessLocalFrontendFeedbackStateV1,
        repr=False,
    )
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    profile_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    profile_redirect_return_to: str | None = field(default=None, repr=False)
    stateful_creation_notices: dict[str, str] = field(default_factory=dict, repr=False)
    language_context: LanguageContextV1 = field(default_factory=LanguageContextV1, repr=False)
    settings_editor: SettingsEditorV1 | None = field(default=None, repr=False)
    settings_serial: int = 0
    creation_setups: dict[str, SeatSetupV1] = field(default_factory=dict, repr=False)
    setup_serial: int = 0
    recording_deletion: RecordingDeletionState = field(
        default_factory=_new_recording_deletion_state, repr=False)
    saved_match_analyses: SavedMatchAnalyses = field(
        default_factory=_new_saved_match_analyses, repr=False)
    automatic_match_learning: object | None = field(default=None, repr=False)
    automatic_learning_ui: object = field(default_factory=_new_automatic_learning_ui, repr=False)
    historical_reviews: object = field(default_factory=_new_historical_reviews, repr=False)
    whole_match: object = field(default_factory=_new_whole_review, repr=False)
    session_batch: object = field(default_factory=_new_whole_review, repr=False)
    pickup_reviews: dict[str, RecordedPickupOperation] = field(default_factory=dict, repr=False)
    recording_task: str | None = None

    def __post_init__(self) -> None:
        from .stateful_context import ManagedStatefulContextV1

        if type(self.managed_home) is not ManagedHomeV1:
            raise ValueError("managed_home must be an exact ManagedHomeV1.")
        if type(self.browser_state) is not BrowserSafeApplicationStateV1:
            raise ValueError("browser_state must be an exact browser-safe state.")
        if type(self.analyze_state) is not ProcessLocalFrontendWorkflowStateV1:
            raise ValueError("analyze_state must be exact process-local workflow state.")
        if type(self.review_state) is not ProcessLocalFrontendWorkflowStateV1:
            raise ValueError("review_state must be exact process-local workflow state.")
        if type(self.form_feedback) is not ProcessLocalFrontendFeedbackStateV1:
            raise ValueError("form_feedback must be exact process-local feedback state.")
        if type(self.managed_stateful) is not ManagedStatefulContextV1:
            raise ValueError("managed_stateful must be exact managed stateful context.")
        if type(self.frontend_profile) is not FrontendProfileStateV1:
            raise ValueError("frontend_profile must be exact private profile state.")
        if self.frontend_profile.profile_path != self.managed_home.root / "frontend-profile.json":
            raise ValueError("Frontend profile path must be one direct managed-root child.")
        if self.profile_redirect_return_to is not None:
            raise ValueError("A new app context must not retain a profile redirect.")
        if self.stateful_creation_notices:
            raise ValueError("A new app context must not retain creation notices.")

    @classmethod
    def create(cls, managed_home: ManagedHomeV1) -> AppWebContextV1:
        from .stateful_context import ManagedStatefulContextV1

        return cls(
            managed_home=managed_home,
            browser_state=build_browser_safe_application_state_v1(),
            managed_stateful=ManagedStatefulContextV1(managed_home=managed_home),
            frontend_profile=build_frontend_profile_state_v1(managed_home.root),
        )
