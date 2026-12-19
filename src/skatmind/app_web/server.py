from __future__ import annotations

import hmac
import json
import re
import secrets
import socket
import threading
from contextlib import ExitStack, nullcontext
from dataclasses import replace
from email.message import Message
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from time import monotonic
from urllib.parse import parse_qs, quote, urlsplit

from skatmind.capture_web.contracts import MATCH_CAPTURE_WEB_MAX_REQUEST_BYTES
from skatmind.corpus_web.contracts import LEARNING_CORPUS_WEB_MAX_REQUEST_BYTES
from skatmind.corpus_web.downloads import (
    LearningCorpusPreparedDownloadUnavailableError,
)
from skatmind.corpus_web.uploads import parse_learning_corpus_multipart_upload_v1
from skatmind.errors import SkatMindError, SkatMindInvariantError, SkatMindWorkflowError
from skatmind.match_workspace_persistence_codec import resume_match_workspace_document_v1

from . import pickup_review, session_batch_routes
from .accounting_forms import ACCOUNTING_ROUTES, CENT_ROUTES
from .accounting_frontend import dispatch_accounting
from .accounting_rendering import render_accounting
from .automatic_learning_routes import (
    AUTOMATIC_BODY_LIMIT,
    AUTOMATIC_PAGE,
    AUTOMATIC_POST_ROUTES,
    AUTOMATIC_VIEW,
    automatic_html_route,
)
from .bidding_capture import bid_draft_location, bidding_binding, check_bid_draft, save_bidding
from .card_entry_http import (
    CARD_ENTRY_ROUTES,
    MATCH_CARD_OPERATIONS,
    dispatch_card_entry,
    match_card_binding,
)
from .compact_declaration_http import (
    DeclarationConflict,
    declaration_binding,
    dispatch_compact_declaration,
)
from .context import AppWebContextV1
from .contracts import APP_ROUTE_PATHS
from .cross_area_transfer import (
    transfer_active_match_report_to_corpus_v1,
    transfer_active_match_workspace_to_corpus_v1,
)
from .debrief_frontend import (
    DEBRIEF_POST_ROUTES,
    DebriefUnavailable,
    available_reports,
    collection_scope,
)
from .debrief_http import (
    DEBRIEF_FROM_PATTERN,
    DEBRIEF_INPUTS_PATTERN,
    DEBRIEF_PAGE_PATTERN,
    DEBRIEF_RESOURCE_PATTERN,
    handle_debrief_get,
    handle_debrief_post,
)
from .debrief_rendering import (
    overview_title,
    render_available_reports,
    render_debrief,
    render_report_collection_actions,
)
from .event_context_forms import EVENT_ROUTES
from .event_context_frontend import dispatch_event_context
from .event_context_rendering import render_event_context
from .form_parsing import FormValuesV1
from .form_registry import (
    FRONTEND_FORM_REGISTRY,
    UNIFIED_FRONTEND_POST_ROUTES,
    FrontendFormDefinitionV1,
    capture_safe_submitted_values_v1,
    get_frontend_form_by_key_v1,
    resolve_frontend_form_v1,
    validate_frontend_form_registry_v1,
)
from .friendly_creation_rendering import render_profile_driven_match_creation_v1
from .frontend_profile_contracts import effort_preferences
from .frontend_profile_operations import (
    FRONTEND_LANGUAGE_ACTION_ROUTE,
    FRONTEND_PROFILE_ACTION_ROUTES,
    FRONTEND_PROFILE_MANAGED_LABEL_ACTION_ROUTE,
    FRONTEND_PROFILE_PREFERENCES_ACTION_ROUTE,
    FRONTEND_PROFILE_RECOMMENDED_RESET_ACTION_ROUTE,
    FRONTEND_PROFILE_RESET_ACTION_ROUTE,
    PICKUP_OPERATION_PAGE,
    FrontendProfilePersistenceConflictError,
    InvalidFrontendProfileResetRequiredError,
    StaleFrontendProfileGenerationError,
    is_safe_frontend_return_path_v1,
    reset_frontend_profile_v1,
    reset_frontend_recommended_defaults_v1,
    save_prepared_frontend_profile_v1,
    set_frontend_language_v1,
)
from .frontend_profile_persistence import FrontendProfilePersistenceSizeError
from .frontend_profile_state import (
    project_browser_safe_frontend_profile_state_v1,
)
from .guided_contracts import (
    ANALYZE_ACTION_ROUTE_PATHS,
    ANALYZE_IMPORT_JSON_ACTION_ROUTE_PATH,
    ANALYZE_REQUEST_DOWNLOAD_ROUTE_PATH,
    ANALYZE_RESET_ACTION_ROUTE_PATH,
    ANALYZE_RESULT_DOWNLOAD_ROUTE_PATH,
    ANALYZE_RUN_GUIDED_ACTION_ROUTE_PATH,
    ANALYZE_RUN_IMPORTED_ACTION_ROUTE_PATH,
    GUIDED_ACTION_ROUTE_PATHS,
    GUIDED_DOWNLOAD_ROUTE_PATHS,
    POSITION_REQUEST_DOWNLOAD_FILENAME,
    POSITION_RESULT_DOWNLOAD_FILENAME,
    REVIEW_APPEND_PLAY_ACTION_ROUTE_PATH,
    REVIEW_BACK_ACTION_ROUTE_PATH,
    REVIEW_IMPORT_JSON_ACTION_ROUTE_PATH,
    REVIEW_REQUEST_DOWNLOAD_FILENAME,
    REVIEW_REQUEST_DOWNLOAD_ROUTE_PATH,
    REVIEW_RESET_ACTION_ROUTE_PATH,
    REVIEW_RESULT_DOWNLOAD_FILENAME,
    REVIEW_RESULT_DOWNLOAD_ROUTE_PATH,
    REVIEW_RUN_GUIDED_ACTION_ROUTE_PATH,
    REVIEW_RUN_IMPORTED_ACTION_ROUTE_PATH,
    REVIEW_START_ACTION_ROUTE_PATH,
    REVIEW_UNDO_PLAY_ACTION_ROUTE_PATH,
    REVIEW_UPDATE_DEAL_ACTION_ROUTE_PATH,
    REVIEW_UPDATE_DECLARATION_ACTION_ROUTE_PATH,
    REVIEW_UPDATE_DISCARDS_ACTION_ROUTE_PATH,
    REVIEW_UPDATE_OPTIONS_ACTION_ROUTE_PATH,
    REVIEW_UPDATE_PLAYERS_ACTION_ROUTE_PATH,
)
from .historical_review_retention import manual_delivery_operation
from .historical_review_routes import HISTORICAL_POST_ROUTES
from .json_transfer import FRONTEND_JSON_MAX_FILE_BYTES, parse_frontend_json_import_v1
from .language_context import (
    LanguageContextConflict,
    capture_language_source_v1,
    language_return_location_v1,
    validate_language_page_v1,
    validate_language_source_v1,
)
from .language_form_preservation import (
    apply_language_page_values_v1,
    instrument_language_forms_v1,
    parse_language_page_values_v1,
)
from .learning_direct_entry import (
    LEARNING_ADD_ROUTE,
    LEARNING_ENTRY_BODY_LIMIT,
    LEARNING_ENTRY_LOCATION,
    LEARNING_REFRESH_ROUTE,
    learning_selection_v1,
)
from .learning_direct_entry_http import dispatch_learning_direct_entry
from .learning_frontend import (
    build_unified_learning_download_v1,
    build_unified_learning_state_v1,
    clear_unified_learning_report_sources_v1,
    create_unified_learning_corpus_v1,
    import_report_source_bytes_into_unified_learning_v1,
    import_workspace_bytes_into_unified_learning_v1,
    open_unified_learning_corpus_v1,
    prepare_unified_learning_artifacts_v1,
    reload_unified_learning_corpus_v1,
    remove_unified_learning_report_source_v1,
    select_unified_learning_current_snapshot_v1,
)
from .learning_outcome_navigation import (
    LEARNING_PREPARED_PATTERN,
    PREPARED_DOWNLOAD,
    prepared_download_commit,
    prepared_result_location,
    resolve_prepared_scope,
)
from .live_analysis_downloads import SESSION_DOWNLOAD, match_download, session_download
from .live_hand_draft import (
    current_draft,
    hand_view,
    handle_hand_navigation,
    strip_hand_controls,
    winner_turn,
)
from .local_time_forms import canonical_time_payload
from .local_time_http import (
    dispatch_local_metadata,
    local_time_context,
    prepare_match_creation_time,
)
from .managed_item_contracts import MANAGED_ITEM_MAX_IMPORT_BYTES
from .managed_item_discovery import (
    apply_managed_item_display_labels_v1,
    discover_managed_items_v1,
)
from .managed_item_import import parse_managed_item_json_upload_v1
from .managed_item_storage import (
    build_managed_item_handle_v1,
    build_managed_item_storage_name_v1,
)
from .match_decision_selection import (
    MATCH_DECISION_SELECTION_ROUTE,
    MatchDecisionSelectionConflict,
    apply_match_decision_selection,
    match_decision_selection_binding,
    match_decision_source_scope,
    require_bound_match_decision,
    select_match_decision,
)
from .match_declaration_drafts import (
    MATCH_RECORDING_INPUT_ROUTE,
    DeclarationDraftConflict,
    assemble_recording_input,
    bridge_independent_evidence_feedback,
    continue_native_match_draft,
    distribute_recording_input,
    has_recording_evidence_error,
    take_recording_draft,
)
from .match_frontend import (
    MatchAnalysisOwner,
    build_unified_match_export_download_v1,
    build_unified_match_state_v1,
    build_unified_match_workspace_download_v1,
    create_unified_match_v1,
    execute_unified_match_analysis_v1,
    get_unified_match_report_v1,
    import_unified_match_v1,
    open_unified_match_v1,
    reload_unified_match_v1,
    select_unified_match_position_v1,
)
from .match_live_advice import (
    MATCH_LIVE_ROUTES,
    expire_changed_match_live,
    match_bidding_score,
    match_live_binding,
    match_live_delivery_guard,
)
from .match_live_http import handle_match_input
from .match_recovery import RECOVERY_ROUTES, MatchRecoveryConflict, recording_selections
from .match_recovery_http import dispatch_match_recovery
from .match_recovery_rendering import render_match_recovery
from .match_report_returns import REPORT_RETURN, report_returns, require_report_return
from .match_review_context import match_review_binding_v1, require_match_review_binding_v1
from .match_review_rendering import render_match_review_v1
from .match_rollout_frontend import execute_unified_match_rollout, project_match_rollout_form
from .operation_feedback import (
    continue_operation_feedback,
    deliver_operation_feedback,
    feedback_lock,
    feedback_source,
)
from .pickup_recording import save_pickup
from .player_seat_setup import (
    MATCH_PERSON_SETUP_ACTIONS,
    current_seat_setup_v1,
    submit_seat_setup_v1,
)
from .profile_driven_creation import (
    PROFILE_DRIVEN_LEARNING_CREATE_FIELDS,
    PROFILE_DRIVEN_MATCH_CREATE_FIELDS,
    PROFILE_DRIVEN_SESSION_CREATE_FIELDS,
    prepare_profile_driven_learning_creation_v1,
    prepare_profile_driven_match_creation_v1,
    prepare_profile_driven_session_creation_v1,
)
from .profile_player_contracts import (
    ManagedItemDisplayLabelV1,
)
from .profile_player_operations import (
    set_managed_item_display_label_v1,
)
from .recorded_review_opening import (
    OPEN_RECORDING_ROUTE,
    RECORDED_REVIEW_ROUTE,
    RecordingOpenConflict,
    open_recording_for_review_v1,
    require_recording_fresh_v1,
)
from .recorded_review_rendering import render_recorded_review_chooser_v1
from .recording_deletion import (
    DELETION_BODY_LIMIT,
    DELETION_PAGE,
    DELETION_POST_ROUTES,
    invalidate_deletion_activation,
)
from .recording_deletion_http import (
    deletion_error_key,
    deletion_notice,
    dispatch_recording_deletion,
    render_deletion_page,
    render_foreign_deletion_error,
)
from .rendering import (
    render_app_content_page_v1,
    render_app_error_page_v1,
    render_app_page_v1,
    render_authorization_failure_v1,
    render_language_context_conflict_v1,
    render_language_return_v1,
    suppress_learning_result_autofocus_v1,
)
from .saved_match_analyses import (
    RETRY_MATCH_ROUTE,
    SAVED_MATCH_PATTERN,
    SAVED_MATCH_ROUTE,
    handle_retry_saving,
    handle_saved_analysis_get,
    live_retention_delivery,
    saved_analyses_link,
)
from .security import (
    APP_WEB_BIND_HOST,
    app_web_security_headers_v1,
    build_app_web_cookie_v1,
    create_app_web_token_v1,
    has_valid_app_web_cookie_v1,
    validate_app_web_host_v1,
    validate_app_web_origin_v1,
)
from .session_declaration_correction import CORRECTION_BODY_LIMIT, CORRECTION_ROUTES
from .session_declaration_correction_http import handle_session_correction
from .session_form_translation import (
    build_session_edit_from_form_v1,
    build_session_historical_execution_options_from_form_v1,
    build_session_position_options_from_form_v1,
)
from .session_frontend import (
    apply_guided_session_edit_v1,
    build_guided_session_persistence_download_v1,
    create_guided_session_v1,
    default_guided_session_execution_options_v1,
    execute_guided_session_historical_v1,
    execute_guided_session_position_v1,
    get_guided_session_import_product_id_v1,
    import_guided_session_v1,
    open_guided_session_v1,
    reload_guided_session_v1,
    rewind_guided_session_v1,
)
from .session_learning_rendering import session_links
from .session_live_advice import (
    LIVE_ROUTES,
    after_live_edit,
    configure_live,
    control_binding,
    expire_changed_cent_advice,
    live_delivery_guard,
    reserve_live_attempt,
    run_live_attempt,
)
from .session_recorded_review import (
    RecordedDecisionReviewConflictError,
    execute_recorded_session_decision_v1,
    require_recorded_review_file_fresh_v1,
)
from .session_recorded_review_form import (
    RecordedRolloutFormError,
    parse_recorded_review_selection_v1,
    recorded_review_feedback_v1,
    recorded_rollout_feedback_v1,
    recorded_rollout_notice_feedback_v1,
)
from .settings_forms import SettingsEditorV1, dispatch_settings_form_v1
from .stateful_localization import managed_name
from .stateful_rendering import render_managed_category_landing_v1
from .task_first_learning_rendering import (
    render_task_first_learning_v1,
    render_task_first_transfer_v1,
)
from .task_first_match_rendering import match_preparation, render_task_first_match_v1
from .task_first_match_state import build_task_first_match_page_state_v1
from .task_first_projections import project_task_first_match_v1
from .task_first_session_rendering import render_task_first_session_v1
from .time_zone_preferences import set_frontend_time_zone
from .translation_catalog import translate_frontend_message_v1
from .validation_contracts import (
    FRONTEND_VALIDATION_PRESERVATION_VERSION,
    FrontendSubmittedFormStateV1,
    FrontendValidationIssueV1,
)
from .validation_mapping import (
    map_frontend_exception_v1,
    upload_validation_issues_v1,
)
from .validation_rendering import (
    apply_validation_feedback_to_html_v1,
    instrument_registered_forms_v1,
)
from .whole_match_routes import ACTIONS as WHOLE_MATCH_ACTIONS
from .whole_match_routes import ORIGIN as WHOLE_MATCH_ORIGIN
from .whole_match_routes import SCOPES as MATCH_SCOPES
from .whole_match_routes import WATCH, batch_page
from .workflow_operations import (
    FrontendWorkflowValidationError,
    back_review_v1,
    reset_workflow_v1,
    run_guided_analyze_v1,
    run_guided_review_v1,
    run_imported_request_v1,
    start_review_v1,
    store_frontend_import_v1,
    undo_review_play_v1,
    update_review_v1,
)
from .workflow_state import (
    FrontendWorkflowExecutionConflictError,
    StaleFrontendWorkflowRevisionError,
)

APP_WEB_MAX_REQUEST_BYTES = FRONTEND_JSON_MAX_FILE_BYTES + 4_096
_MANAGED_IMPORT_MAX_REQUEST_BYTES = MANAGED_ITEM_MAX_IMPORT_BYTES + 4_096

_ASSETS = {
    "/assets/app.css": (
        "skatmind.app_web",
        "assets/app.css",
        "text/css; charset=utf-8",
    ),
    "/matches/assets/capture.css": (
        "skatmind.capture_web",
        "assets/capture.css",
        "text/css; charset=utf-8",
    ),
    "/matches/assets/capture.js": (
        "skatmind.app_web",
        "assets/workflow.js",
        "text/javascript; charset=utf-8",
    ),
    "/learning/assets/corpus.css": (
        "skatmind.corpus_web",
        "assets/corpus.css",
        "text/css; charset=utf-8",
    ),
    "/learning/assets/corpus.js": (
        "skatmind.corpus_web",
        "assets/corpus.js",
        "text/javascript; charset=utf-8",
    ),
}
_BODY_METHODS = {"POST", "PUT", "PATCH"}
_MUTATION_METHODS = _BODY_METHODS | {"DELETE"}
_PERCENT_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
_MATCH_POSITION_PATTERN = re.compile(r"^/matches/position/([1-9]|[12][0-9]|3[0-6])$")
_MATCH_REVIEW_PATTERN = re.compile(r"^/matches/review/([1-9]|[12][0-9]|3[0-6])$")
_MATCH_REPORT_PATTERN = re.compile(r"^/matches/reports/([0-9a-f]{64})$")
_MATCH_REPORT_JSON_PATTERN = re.compile(r"^/matches/api/v1/reports/([0-9a-f]{64})\.json$")
_MATCH_ROLLOUT_REQUEST_PATTERN = re.compile(
    r"^/matches/api/v1/reports/([0-9a-f]{64})/rollout-request\.json$")
_MATCH_REPORT_SOURCE_PATTERN = re.compile(
    r"^/matches/api/v1/reports/([0-9a-f]{64})/strategy-source\.json$"
)
_MATCH_EXPORT_ROUTES = {
    "/matches/api/v1/exports/materialization.json": "materialization",
    "/matches/api/v1/exports/historical-games.json": "historical_games",
    "/matches/api/v1/exports/training-sources.json": "training_sources",
    "/matches/api/v1/exports/historical-list-input.json": "historical_list_input",
    "/matches/api/v1/exports/historical-list-aggregation.json": ("historical_list_aggregation"),
}
_LEARNING_DOWNLOAD_ROUTES = {
    "/learning/downloads/player-catalog.json": "player_catalog",
    "/learning/downloads/human-evidence.json": "human_evidence",
    "/learning/downloads/strategy-teacher-evidence.json": ("strategy_teacher_evidence"),
    "/learning/downloads/learning-dataset-v2.json": "learning_dataset_v2",
    "/learning/downloads/known-player-partitions.json": "known_player_partitions",
    "/learning/downloads/unseen-player-partitions.json": "unseen_player_partitions",
    "/learning/downloads/cross-game-summary.json": "cross_game_summary",
    "/learning/downloads/tactical-motif-evidence.json": "tactical_motif_evidence",
    "/learning/downloads/tactical-motif-cross-game-summary.json": (
        "tactical_motif_cross_game_summary"
    ),
    "/learning/downloads/tactical-cross-game-coaching.json": ("tactical_cross_game_coaching"),
}
_SESSION_DOWNLOAD_ROUTES = {
    "/sessions/downloads/session.json",
    "/sessions/downloads/request.json",
    "/sessions/downloads/result.json",
    "/sessions/downloads/rollout-request.json",
    "/sessions/downloads/rollout-result.json",
}
_STATEFUL_POST_ROUTES = {
    "/sessions/compare-pickup", "/matches/compare-pickup",
    *WHOLE_MATCH_ACTIONS,
    *session_batch_routes.ACTIONS,
    "/learning/analysis-selection",
    *ACCOUNTING_ROUTES,
    *CENT_ROUTES,
    *EVENT_ROUTES,
    *HISTORICAL_POST_ROUTES,
    *AUTOMATIC_POST_ROUTES,
    MATCH_RECORDING_INPUT_ROUTE,
    *DEBRIEF_POST_ROUTES,
    *CORRECTION_ROUTES,
    *DELETION_POST_ROUTES,
    OPEN_RECORDING_ROUTE,
    "/sessions/create",
    "/sessions/import",
    "/sessions/open",
    "/sessions/reload",
    "/sessions/command",
    *CARD_ENTRY_ROUTES,
    *LIVE_ROUTES,
    *MATCH_LIVE_ROUTES,
    "/sessions/undo",
    "/sessions/analyze",
    "/sessions/review",
    "/sessions/review-decision",
    "/sessions/review-whole-game",
    "/sessions/retry-saving",
    "/matches/import",
    "/matches/open",
    "/matches/api/v1/create",
    "/matches/api/v1/reload",
    "/matches/api/v1/operation",
    "/matches/api/v1/analysis",
    "/matches/review-whole-game",
    MATCH_DECISION_SELECTION_ROUTE,
    RETRY_MATCH_ROUTE,
    "/matches/transfer-workspace",
    "/matches/transfer-report",
    *RECOVERY_ROUTES,
    "/learning/create",
    LEARNING_ADD_ROUTE,
    "/learning/open",
    "/learning/api/v1/operations",
}
validate_frontend_form_registry_v1()
if set(UNIFIED_FRONTEND_POST_ROUTES) != (
    set(GUIDED_ACTION_ROUTE_PATHS) | set(FRONTEND_PROFILE_ACTION_ROUTES) | _STATEFUL_POST_ROUTES
):
    raise RuntimeError("Unified frontend POST Routes and the form registry diverged.")
_CONTENT_TITLE_KEYS = {
    "Sessions": "page.sessions.title",
    "Match capture": "page.matches.title",
    "Learning & cross-game insights": "page.learning.title",
    "Guided Session": "page.session_current.title",
    "Managed Match capture": "page.match_current.title",
    "Create a managed Match": "page.match_create.title",
    "Managed Learning Corpus": "page.learning.title",
}
_COMMON_ERROR_MESSAGE_KEYS = {
    "A local filesystem operation failed.": "error.filesystem.message",
    "An internal server error occurred.": "error.internal.message",
    "The request could not be validated.": "error.bad_request.message",
    "This method is not available for the requested page.": ("error.method_not_allowed.message"),
    "Not found.": "error.not_found.message",
    "Prepared sources changed.": "error.conflict.message",
    "The selected process-local artifact is stale.": "error.conflict.message",
    "This form is stale. Reload the page and try again.": "error.stale_form.message",
    "The imported SkatMind workflow is not supported on this page.": ("error.bad_request.message"),
    "The submitted request is too large.": "error.request_too_large.message",
    "Use the form content type shown by this page.": ("error.unsupported_content_type.message"),
    "The submitted form could not be validated.": "error.bad_request.message",
    "Reset the invalid local profile from About before changing local settings.": (
        "error.profile_invalid.message"
    ),
}


def _prepared_download_route(path: str) -> tuple[str, str] | None:
    if bound := PREPARED_DOWNLOAD.fullmatch(path):
        kind = _LEARNING_DOWNLOAD_ROUTES.get("/learning" + bound[2])
        if kind is not None:
            return bound[1], kind
    return None


def _is_stateful_get_route(path: str) -> bool:
    return (
        PICKUP_OPERATION_PAGE.fullmatch(path) or
        automatic_html_route(path) or AUTOMATIC_VIEW.fullmatch(path) is not None or
        batch_page(path) or WATCH.fullmatch(path) or
        session_batch_routes.review_page(path) or session_batch_routes.WATCH.fullmatch(path) or
        session_batch_routes.ORIGIN.fullmatch(path) or
        path == SAVED_MATCH_ROUTE or SAVED_MATCH_PATTERN.fullmatch(path) is not None or
        WHOLE_MATCH_ORIGIN.fullmatch(path) is not None or
        path
        in {
            DELETION_PAGE,
            "/cent",
            "/sessions/current",
            "/matches/new",
            "/matches/current",
            "/matches/api/v1/state",
            "/matches/downloads/workspace.json",
            "/learning/current",
            "/learning/collections",
            LEARNING_REFRESH_ROUTE,
            "/learning/api/v1/state",
        }
        or path in _SESSION_DOWNLOAD_ROUTES
        or SESSION_DOWNLOAD.fullmatch(path) is not None
        or path in _MATCH_EXPORT_ROUTES
        or path in _LEARNING_DOWNLOAD_ROUTES
        or _prepared_download_route(path) is not None
        or LEARNING_PREPARED_PATTERN.fullmatch(path) is not None
        or DEBRIEF_FROM_PATTERN.fullmatch(path) is not None
        or DEBRIEF_INPUTS_PATTERN.fullmatch(path) is not None
        or DEBRIEF_PAGE_PATTERN.fullmatch(path) is not None
        or DEBRIEF_RESOURCE_PATTERN.fullmatch(path) is not None
        or _MATCH_POSITION_PATTERN.fullmatch(path) is not None
        or _MATCH_REVIEW_PATTERN.fullmatch(path) is not None
        or _MATCH_REPORT_PATTERN.fullmatch(path) is not None
        or REPORT_RETURN.fullmatch(path) is not None
        or _MATCH_REPORT_JSON_PATTERN.fullmatch(path) is not None
        or _MATCH_REPORT_SOURCE_PATTERN.fullmatch(path) is not None
        or _MATCH_ROLLOUT_REQUEST_PATTERN.fullmatch(path) is not None
    )


_REJECT_DRAIN_MAX_BYTES = 65_536
_REJECT_DRAIN_TIMEOUT_SECONDS = 0.25


class SkatMindAppWebServerV1(ThreadingHTTPServer):
    """One loopback-only server for the unified local application shell."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        context: AppWebContextV1,
        *,
        port: int = 0,
        token: str | None = None,
    ) -> None:
        if type(context) is not AppWebContextV1:
            raise ValueError("context must be an exact AppWebContextV1.")
        if type(port) is not int or not 0 <= port <= 65_535:
            raise ValueError("port must be 0 or an integer from 1 through 65535.")
        if token is not None and (
            type(token) is not str or not token or any(character in token for character in ";\r\n")
        ):
            raise ValueError("token must be null or safe non-empty text.")
        self.app_context = context
        self.app_token = token if token is not None else create_app_web_token_v1()
        super().__init__((APP_WEB_BIND_HOST, port), SkatMindAppWebRequestHandlerV1)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def bootstrap_url(self) -> str:
        token = quote(self.app_token, safe="")
        return f"http://{APP_WEB_BIND_HOST}:{self.port}/?token={token}"

    @property
    def origin(self) -> str:
        return f"http://{APP_WEB_BIND_HOST}:{self.port}"


class SkatMindAppWebRequestHandlerV1(BaseHTTPRequestHandler):
    server: SkatMindAppWebServerV1

    def __getattr__(self, name: str):
        if name.startswith("do_"):
            return self._unsupported_method
        raise AttributeError(name)

    def parse_request(self) -> bool:
        parsed = super().parse_request()
        if parsed and self.request_version == "HTTP/0.9":
            self.request_version = self.protocol_version
            self.send_error(HTTPStatus.HTTP_VERSION_NOT_SUPPORTED)
            return False
        return parsed

    def log_message(self, _format: str, *_args: object) -> None:
        """Disables access logs so bootstrap tokens cannot enter logs."""

    def send_error(
        self,
        code: int,
        message: str | None = None,
        explain: str | None = None,
    ) -> None:
        """Keeps parser-level HTTP failures on the hardened response path."""

        del message, explain
        if self.request_version == "HTTP/0.9":
            self.request_version = self.protocol_version
        self._send_common_error(code)

    def _headers(
        self,
        status: int,
        content_type: str,
        length: int,
        *,
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        for name, value in app_web_security_headers_v1():
            self.send_header(name, value)
        for name, value in extra_headers:
            self.send_header(name, value)
        self.end_headers()

    def _send_bytes(
        self,
        status: int,
        content: bytes,
        *,
        content_type: str,
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> None:
        guard = getattr(self, "_retained_delivery_guard", None)
        self._retained_delivery_guard = None
        # A valid executed incomplete rollout is delivered with HTTP 400. Its
        # retained evidence and save capability still require final authorization.
        if guard is not None:
            try:
                guard()
            except (RecordingOpenConflict, OSError, ValueError, SkatMindError):
                # Do not re-enter the rejected form's stale Report/receipt renderer.
                self._rendered_language_source = None
                recovery = getattr(self, "_retained_delivery_recovery", None)
                if recovery is not None:
                    self._retained_delivery_recovery = None
                    recovery()
                    return
                self._send_common_error(HTTPStatus.CONFLICT)
                return
        rejected = status >= HTTPStatus.BAD_REQUEST
        if rejected:
            self.close_connection = True
            extra_headers = (*extra_headers, ("Connection", "close"))
        try:
            if rejected:
                self.connection.settimeout(_REJECT_DRAIN_TIMEOUT_SECONDS)
            commit = getattr(self, "_download_commit", None)
            self._download_commit = None
            with ExitStack() as authority:
                if commit is not None:
                    # Only admission failures can still send an error response.
                    # A transport failure once headers start must just close.
                    try:
                        authority.enter_context(commit)
                    except (StaleFrontendWorkflowRevisionError, OSError, ValueError, SkatMindError):
                        self._send_common_error(HTTPStatus.CONFLICT)
                        return
                self._headers(
                    status,
                    content_type,
                    len(content),
                    extra_headers=extra_headers,
                )
            self.wfile.write(content)
            if rejected:
                self._finish_rejected_response()
        except OSError:
            # Only transport I/O is guarded. A partial write is not a filesystem
            # failure and must never trigger a second response.
            self.close_connection = True

    def _finish_rejected_response(self) -> None:
        """Response-first staged close with finite opaque cleanup (RFC 9112 9.6)."""
        self.wfile.flush()
        self.connection.shutdown(socket.SHUT_WR)
        deadline = monotonic() + _REJECT_DRAIN_TIMEOUT_SECONDS
        remaining = _REJECT_DRAIN_MAX_BYTES
        while remaining:
            timeout = deadline - monotonic()
            if timeout <= 0:
                break
            self.connection.settimeout(timeout)
            # read1 includes prefetched input and performs at most one socket read.
            # Ignore framing: discarded bytes must never become another request.
            chunk = self.rfile.read1(min(8192, remaining))
            if not chunk:
                break
            remaining -= len(chunk)

    def _send_text(
        self,
        status: int,
        content: str,
        *,
        content_type: str = "text/plain; charset=utf-8",
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> None:
        source = getattr(self, "_rendered_language_source", None)
        if content_type == "text/html; charset=utf-8" and source is not None:
            content, manifest = instrument_language_forms_v1(content)
            pending = getattr(self, "_language_return", None)
            try:
                validate_language_source_v1(self.server.app_context, source,
                    check_files=(source.route == "/learning/current"
                        or LEARNING_PREPARED_PATTERN.fullmatch(source.route) is not None))
                if getattr(self, "_language_only_return", False):
                    with self.server.app_context.lock:
                        if (self.server.app_context.frontend_profile.generation
                                != self._language_return_generation):
                            raise LanguageContextConflict
                if pending is not None:
                    page, overlay = pending
                    validate_language_page_v1(self.server.app_context, page)
                    if (page.native_match_draft_deadline is not None
                            and monotonic() >= page.native_match_draft_deadline):
                        self._declaration_draft_conflict_page(source.route)
                        return
                    if overlay is not None:
                        if manifest != page.manifest:
                            raise LanguageContextConflict
                        content = apply_language_page_values_v1(content, overlay)
            except DeclarationDraftConflict:
                self._declaration_draft_conflict_page(source.route)
                return
            except LanguageContextConflict:
                self._rendered_language_source = None
                if (getattr(self, "_native_declaration_values", None) is not None
                        or pending is not None and pending[0].native_match_draft is not None):
                    self._declaration_draft_conflict_page(source.route)
                    return
                self._language_conflict_page(source.route)
                return
            content = deliver_operation_feedback(self, content, status=status)
            native_draft = None
            native_deadline = getattr(self, "_native_draft_deadline", None)
            native_authorization = getattr(self, "_native_draft_authorization", None)
            values = getattr(self, "_native_declaration_values", None)
            if values is not None:
                from .language_form_preservation import LanguagePageValuesV1

                target = next(form for form in manifest.forms
                    if any(field.field_key == "evidence_original_skat" for field in form.fields))
                native_draft = LanguagePageValuesV1(((target.identity, values),), tuple(
                    bool(re.search(r'\sopen(?:[\s=>])', tag))
                    for tag in re.findall(r'<details\b[^>]*>', content)))
            elif pending is not None:
                native_draft = continue_native_match_draft(*pending)
                native_deadline = pending[0].native_match_draft_deadline
                native_authorization = pending[0].native_match_draft_authorization
            # Admission can change after source validation. Register the page
            # only while the same analysis still owns the rejection.
            owner = getattr(self, "_match_analysis_owner", None)
            app = self.server.app_context
            with (owner.active.capture.lock if owner else nullcontext()), app.lock:
                if owner is not None and not owner.current(app):
                    raise LanguageContextConflict
                token = app.language_context.retain(source, manifest,
                    getattr(self, "_visible_operation_feedback", None),
                    bid_draft=self._bid_draft,
                    native_match_draft=native_draft, native_match_draft_deadline=native_deadline,
                    native_match_draft_authorization=native_authorization)
            content = content.replace(
                '<span class="language-buttons">',
                f'<input type="hidden" name="_frontend_language_context" value="{token}">'
                '<span class="language-buttons">', 1)
            if owner := re.search(r'data-(?:open-hand|pickup-owner)="([^"]+)"', content):
                # With scripting disabled the language submitter must carry the
                # editable fields. Keep implicit Enter local to the active editor.
                form_id = owner[1]
                pickup = form_id == "pickup-editor"
                action = "pickup_action" if pickup else "hand_action"
                save = (' name="recording_action" value="set_declaration"'
                        if form_id == "match-recording-input" else '')
                if pickup:
                    save = ' name="pickup_action" value="preview" formnovalidate'
                content = content.replace('<form class="language-selector"',
                    f'<button type="submit" form="{form_id}"{save} hidden tabindex="-1"'
                    ' aria-hidden="true"></button><form class="language-selector"', 1)
                generation = self._frontend_state().profile_generation
                content = re.sub(r'<button type="submit" name="language" value="(de|en)"',
                    lambda m: (f'<button type="submit" form="{form_id}" formnovalidate'
                        f' data-hand-language="{m[1]}" name="{action}"'
                        f' value="language.{m[1]}.{generation}.{token}"'), content)
            if status < 400 and getattr(self, "_language_only_return", False):
                view = None if pending is None or pending[1] is None else pending[1].view
                if has_recording_evidence_error(content):
                    view = None
                content = render_language_return_v1(content,
                    token=getattr(self, "_language_return_token", None), view=view)
        if content_type == "text/html; charset=utf-8":
            # Retained validation may be inserted even into an otherwise successful GET.
            if 'class="error-summary"' in content:
                content = suppress_learning_result_autofocus_v1(content)
            content = distribute_recording_input(content)
        self._send_bytes(
            status,
            content.encode("utf-8"),
            content_type=content_type,
            extra_headers=extra_headers,
        )

    def _host_is_valid(self) -> bool:
        if len(self.headers.get_all("Host", [])) != 1:
            return False
        return validate_app_web_host_v1(self.headers.get("Host"), self.server.port)

    def _cookie_is_valid(self) -> bool:
        if len(self.headers.get_all("Cookie", [])) != 1:
            return False
        return has_valid_app_web_cookie_v1(
            self.headers.get("Cookie"),
            self.server.app_token,
        )

    def _send_authorization_failure(self) -> None:
        self._send_text(
            HTTPStatus.FORBIDDEN,
            render_authorization_failure_v1(self._frontend_state()),
            content_type="text/html; charset=utf-8",
        )

    def _frontend_state(self):
        cached = getattr(self, "_request_frontend", None)
        if cached is not None:
            return cached
        request_headers = getattr(self, "headers", None)
        accept_language_values: list[str] = []
        if isinstance(request_headers, Message):
            try:
                candidate_values = request_headers.get_all("Accept-Language", [])
            except Exception:
                # Parser errors may leave an incomplete optional-locale container.
                candidate_values = []
            if type(candidate_values) is list and all(
                type(value) is str for value in candidate_values
            ):
                accept_language_values = candidate_values
        accept_language = accept_language_values[0] if len(accept_language_values) == 1 else None
        with self.server.app_context.lock:
            profile_state = self.server.app_context.frontend_profile
        self._request_frontend = project_browser_safe_frontend_profile_state_v1(
            profile_state,
            accept_language=accept_language,
        )
        return self._request_frontend

    def _safe_current_return_path(self) -> str:
        raw_path = getattr(self, "path", None)
        if type(raw_path) is not str:
            return "/"
        try:
            path = urlsplit(raw_path).path
        except ValueError:
            return "/"
        if path in {"/sessions/review-decision", "/sessions/review-whole-game"} or getattr(
            self, "_session_page_return", False
        ):
            return "/sessions/current"
        match_position = getattr(self, "_match_page_return", None)
        if match_position is not None:
            view = "review" if getattr(self, "_match_review_return", False) else "position"
            return f"/matches/{view}/{match_position}"
        return path if is_safe_frontend_return_path_v1(path) else "/"

    def _authorize_get(self, path: str, query: str) -> bool:
        if not self._host_is_valid():
            self._send_authorization_failure()
            return False
        language_return = re.fullmatch(r"_language_return=([0-9a-f]{64})", query)
        bid = re.fullmatch(r"_bid_draft=([0-9a-f]{64}\.[1-9][0-9]{1,2})", query)
        if (bid and self._cookie_is_valid()
                and (path == "/sessions/current" or _MATCH_POSITION_PATTERN.fullmatch(path))):
            self._bid_draft = bid[1]
            return True
        declaration_return = re.fullmatch(r"_declaration_return=([0-9a-f]{64})", query)
        if (declaration_return is not None and self._cookie_is_valid()
                and _MATCH_POSITION_PATTERN.fullmatch(path)):
            self._declaration_return_token = declaration_return[1]
            return True
        if (language_return is not None and self._cookie_is_valid()
                and is_safe_frontend_return_path_v1(path)):
            # A server-issued single-use delivery address, not a new return route.
            self._language_return_token = language_return.group(1)
            return True
        if path == "/" and query:
            try:
                query_values = parse_qs(
                    query,
                    keep_blank_values=True,
                    strict_parsing=True,
                )
            except ValueError:
                query_values = {}
            candidate_tokens = query_values.get("token", [])
            if (
                set(query_values) != {"token"}
                or len(candidate_tokens) != 1
                or not hmac.compare_digest(
                    candidate_tokens[0],
                    self.server.app_token,
                )
            ):
                self._send_authorization_failure()
                return False
            self._send_text(
                HTTPStatus.SEE_OTHER,
                "",
                extra_headers=(
                    ("Location", "/"),
                    ("Set-Cookie", build_app_web_cookie_v1(self.server.app_token)),
                ),
            )
            return False
        if self._cookie_is_valid() and path == MATCH_SCOPES and query:
            if selection := re.fullmatch(r"position=([1-9]|[12][0-9]|3[0-6])", query):
                self._redirect(f"/matches/whole-review/game/{selection[1]}")
                return False
        if self._cookie_is_valid() and _MATCH_REVIEW_PATTERN.fullmatch(path) and query:
            # Native GET selector: one canonical integer, immediately normalized
            # to the fragment/query-free presentation route. No Product operation.
            selection = re.fullmatch(r"position=([1-9]|[12][0-9]|3[0-6])", query)
            if selection is not None:
                self._redirect(f"/matches/review/{selection.group(1)}")
                return False
            decision = re.fullmatch(r"decision_index=([1-9]|[12][0-9]|30)", query)
            if decision is not None or query == "choose_decision=1":
                try:
                    active = self._active_match()
                except KeyError:
                    self._send_common_error(HTTPStatus.NOT_FOUND)
                    return False
                with active.capture.lock:
                    select_unified_match_position_v1(active, int(path.rsplit("/", 1)[1]))
                    try:
                        require_recording_fresh_v1(active, "matches")
                        if decision is not None:
                            apply_match_decision_selection(active, int(decision.group(1)))
                        else:
                            active.review_selection_native_ready = False
                            active.review_decision_generation += 1
                            active.rollout_attempt = None
                        with self.server.app_context.lock:
                            self.server.app_context.form_feedback.clear("matches")
                    except RecordingOpenConflict:
                        self._send_common_error(HTTPStatus.CONFLICT)
                        return False
                self._redirect(path + "#match-decision-controls")
                return False
        if query or not self._cookie_is_valid():
            self._send_authorization_failure()
            return False
        return True

    def _authorize_mutation(self) -> bool:
        if not self._host_is_valid() or not self._cookie_is_valid():
            self._send_authorization_failure()
            return False
        if len(self.headers.get_all("Origin", [])) != 1 or not validate_app_web_origin_v1(
            self.headers.get("Origin"),
            self.server.port,
            self.headers.get("Host"),
        ):
            self._send_authorization_failure()
            return False
        return True

    def _page(self, route: str, *, status: int = HTTPStatus.OK) -> None:
        if route in ("/live-play", "/record-after"):
            from .primary_tasks import enter_recording_task
            enter_recording_task(self.server.app_context, route)
        elif route in ("/analyze", "/review"):
            from .primary_tasks import retire_help
            retire_help(self.server.app_context, active_only=True)
        manual = None
        if route == "/review":
            from .historical_review_retention import capture_manual_delivery
            from .saved_historical_reviews import recovery
            try:
                returned = getattr(self, "_language_return", None)
                manual = None if returned is None else returned[0].source.historical_delivery
                if manual is None:
                    manual = capture_manual_delivery(self.server.app_context)
                manual.validate(self.server.app_context)
            except (OSError, ValueError, SkatMindError):
                recovery(self)
                return
            self._retained_delivery_guard = lambda: manual.validate_final(self.server.app_context)
            self._retained_delivery_recovery = lambda: recovery(self)
        self._rendered_language_source = capture_language_source_v1(
            self.server.app_context, route, historical_delivery=manual)
        storage_root = self.server.app_context.managed_home.root if route == "/about" else None
        with self.server.app_context.lock:
            frontend = self._frontend_state()
            profile = self.server.app_context.frontend_profile.document
            from .historical_learning_rendering import manual_receipt
            rendered = render_app_page_v1(
                self.server.app_context.browser_state,
                route,
                storage_root=storage_root,
                analyze_state=self.server.app_context.analyze_state,
                analysis_effort=effort_preferences(profile).analysis_effort,
                review_state=self.server.app_context.review_state,
                review_receipt=manual_receipt(self.server.app_context, frontend.locale)
                    if route == "/review" else "",
                review_download_base=("/review/execution/" + manual.token if manual is not None
                    and manual.state.latest_successful_request is not None
                    and manual.state.latest_successful_request.workflow.value == "historical_game"
                    else None),
                frontend=frontend,
                profile=profile if route == "/settings" else None,
                review_player_names=(
                    tuple(player.display_name for player in profile.known_players)
                    if route == "/review" and profile is not None else ()
                ),
                settings_editor=self.server.app_context.settings_editor,
                return_to=route,
            )
            rendered = self._apply_retained_feedback(
                rendered,
                families=(
                    *(("analyze",) if route == "/analyze" else ()),
                    *(("review",) if route == "/review" else ()),
                    *(("local_settings",) if route == "/settings" else ()),
                    "profile",
                ),
                active_identity=None,
                last_valid_result_retained=(
                    route == "/analyze"
                    and self.server.app_context.analyze_state.latest_successful_result is not None
                )
                or (
                    route == "/review"
                    and self.server.app_context.review_state.latest_successful_result is not None
                ),
            )
            rendered = instrument_registered_forms_v1(
                rendered,
                FRONTEND_FORM_REGISTRY,
            )
        self._send_text(
            status,
            rendered,
            content_type="text/html; charset=utf-8",
        )

    def _error_page(
        self,
        status: int,
        title: str,
        message: str,
        *,
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> None:
        exact_title_key = {
            "Input validation": "error.bad_request.title",
            "Unsupported workflow": "error.unsupported_workflow.title",
        }.get(title)
        if exact_title_key is not None:
            title_key = exact_title_key
        elif title == "Filesystem error":
            title_key = "error.filesystem.title"
        elif status == HTTPStatus.NOT_FOUND:
            title_key = (
                "error.artifact_unavailable.title"
                if title in {"Artifact unavailable", "Download unavailable"}
                else "error.not_found.title"
            )
        elif status == HTTPStatus.CONFLICT:
            title_key = "error.conflict.title"
        elif status == HTTPStatus.REQUEST_ENTITY_TOO_LARGE:
            title_key = "error.request_too_large.title"
        elif status == HTTPStatus.UNSUPPORTED_MEDIA_TYPE:
            title_key = "error.unsupported_content_type.title"
        elif status == HTTPStatus.METHOD_NOT_ALLOWED:
            title_key = "error.method_not_allowed.title"
        elif status >= HTTPStatus.INTERNAL_SERVER_ERROR:
            title_key = "error.internal.title"
        else:
            title_key = "error.bad_request.title"
        message_key = _COMMON_ERROR_MESSAGE_KEYS.get(message, (
            "error.internal.message" if status >= HTTPStatus.INTERNAL_SERVER_ERROR else
            "error.conflict.message" if status == HTTPStatus.CONFLICT else
            "error.bad_request.message"))
        if status == HTTPStatus.NOT_FOUND and title in {
            "Artifact unavailable",
            "Download unavailable",
        }:
            message_key = "error.artifact_unavailable.message"
        self._send_text(
            status,
            render_app_error_page_v1(
                self.server.app_context.browser_state,
                title_key=title_key,
                message_key=message_key,
                frontend=self._frontend_state(),
                return_to=getattr(
                    self,
                    "_profile_action_return_to",
                    self._safe_current_return_path(),
                ),
            ),
            content_type="text/html; charset=utf-8",
            extra_headers=extra_headers,
        )

    def _send_common_error(
        self,
        status: int,
        *,
        extra_headers: tuple[tuple[str, str], ...] = (),
    ) -> None:
        title, message = {
            HTTPStatus.BAD_REQUEST: ("Invalid request", "The request could not be validated."),
            HTTPStatus.NOT_FOUND: ("Page not found", "Not found."),
            HTTPStatus.METHOD_NOT_ALLOWED: (
                "Method not allowed",
                "This method is not available for the requested page.",
            ),
            HTTPStatus.CONFLICT: ("State changed", "Prepared sources changed."),
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE: (
                "Upload too large",
                "The submitted request is too large.",
            ),
            HTTPStatus.UNSUPPORTED_MEDIA_TYPE: (
                "Unsupported content type",
                "Use the form content type shown by this page.",
            ),
            HTTPStatus.INTERNAL_SERVER_ERROR: (
                "Internal server error",
                "An internal server error occurred.",
            ),
        }.get(int(status), ("Invalid request", "The request could not be validated."))
        self._error_page(status, title, message, extra_headers=extra_headers)

    def _content_page(
        self,
        route: str,
        *,
        title: str,
        content: str,
        return_to: str,
        status: int = HTTPStatus.OK,
        extra_stylesheets: tuple[str, ...] = (),
        extra_scripts: tuple[str, ...] = (),
        empty_state_key: str | None = None,
        feedback_family: str | None = None,
        feedback_identity: object | None = None,
        last_valid_result_retained: bool = False,
        untranslated_workflow_body: bool = True,
        task_first: bool | None = None,
        analysis: bool = False,
    ) -> None:
        with self.server.app_context.lock:
            state = self.server.app_context.browser_state
            frontend = self._frontend_state()
        title_key = _CONTENT_TITLE_KEYS.get(title)
        rendered = render_app_content_page_v1(
            state,
            route,
            title=None if title_key is not None else title,
            title_key=title_key,
            content=content,
            frontend=frontend,
            return_to=return_to,
            empty_state_key=empty_state_key,
            extra_stylesheets=extra_stylesheets,
            extra_scripts=extra_scripts,
            untranslated_workflow_body=untranslated_workflow_body,
            task_first=feedback_identity is not None if task_first is None else task_first,
            primary_task=("/review/recorded" if analysis else
                self.server.app_context.recording_task or "/live-play" if route in (
                    "/matches", "/sessions") else route),
        )
        families = (
            (feedback_family, "local_settings", "profile")
            if feedback_family is not None
            else ("local_settings", "profile")
        )
        rendered = assemble_recording_input(rendered)
        rendered = self._apply_retained_feedback(
            rendered,
            families=families,
            active_identity=feedback_identity,
            last_valid_result_retained=last_valid_result_retained,
        )
        rendered = instrument_registered_forms_v1(
            rendered,
            FRONTEND_FORM_REGISTRY,
        )
        self._send_text(
            status,
            rendered,
            content_type="text/html; charset=utf-8",
        )

    def _declaration_draft_conflict_page(self, route: str) -> None:
        self._rendered_language_source = None
        self._send_text(HTTPStatus.CONFLICT, render_app_error_page_v1(
            self.server.app_context.browser_state, title_key="error.conflict.title",
            message_key="validation.declaration.draft_conflict", frontend=self._frontend_state(),
            return_to=route), content_type="text/html; charset=utf-8")

    def _language_conflict_page(self, route: str) -> None:
        self._rendered_language_source = None
        self._send_text(
            HTTPStatus.CONFLICT,
            render_language_context_conflict_v1(
                self.server.app_context.browser_state, self._frontend_state(), route,
                language_saved=(getattr(self, "_language_profile_saved", False)
                                or getattr(self, "_language_return", None) is not None)),
            content_type="text/html; charset=utf-8",
        )

    def _read_body(
        self,
        *,
        max_bytes: int = APP_WEB_MAX_REQUEST_BYTES,
    ) -> tuple[bytes, str]:
        if self.headers.get_all("Transfer-Encoding", []):
            raise ValueError("Transfer-Encoding is not supported.")
        raw_lengths = self.headers.get_all("Content-Length", [])
        if len(raw_lengths) != 1:
            raise ValueError("Content-Length is required exactly once.")
        try:
            length = int(raw_lengths[0])
        except ValueError as error:
            raise ValueError("Content-Length must be an integer.") from error
        if length < 0:
            raise ValueError("Content-Length must not be negative.")
        if length > max_bytes:
            raise OverflowError("Request body is too large.")
        content_types = self.headers.get_all("Content-Type", [])
        if len(content_types) != 1:
            raise ValueError("Content-Type is required exactly once.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ValueError("Request body ended before Content-Length bytes were read.")
        return body, content_types[0]

    def _preselect_shared_form(self, body_prefix: bytes, content_type: str) -> None:
        """Recovers bounded unified form identity before strict body parsing."""

        try:
            path = urlsplit(self.path).path
        except ValueError:
            return
        media_type = content_type.split(";", 1)[0].strip().lower()
        candidates = tuple(
            definition
            for definition in FRONTEND_FORM_REGISTRY
            if definition.action_route == path
            and definition.discriminator_field is not None
            and definition.media_type == media_type
        )
        matches: list[FrontendFormDefinitionV1] = []
        for definition in candidates:
            field = (definition.discriminator_field or "").encode("ascii")
            value = (definition.discriminator_value or "").encode("ascii")
            urlencoded = re.compile(
                rb"(?:^|&)" + re.escape(field) + rb"=" + re.escape(value) + rb"(?:&|$)"
            )
            multipart = re.compile(
                rb'\bname="'
                + re.escape(field)
                + rb'"[^\r\n]*\r\n\r\n'
                + re.escape(value)
                + rb"\r\n"
            )
            if (
                media_type == "application/x-www-form-urlencoded"
                and urlencoded.search(body_prefix) is not None
            ) or (
                media_type == "multipart/form-data" and multipart.search(body_prefix) is not None
            ):
                matches.append(definition)
        compact = [form for form in matches
                   if form.discriminator_field in {
                       "declaration_form", "time_form", "card_evidence_form"}]
        if len(compact) == 1:
            matches = compact
        if len(matches) == 1:
            self._current_form_definition = matches[0]
        elif candidates:
            self._current_form_definition = None
        if media_type == "application/x-www-form-urlencoded":
            report_id = re.search(rb"(?:^|&)report_id=([0-9a-f]{64})(?:&|$)", body_prefix)
            if report_id is not None:
                self._current_match_report_id = report_id.group(1).decode("ascii")

    def _flat_form(
        self,
        body: bytes,
        content_type: str,
        *,
        repeated_cards: bool = False,
    ) -> dict[str, str | list[str]]:
        parsed = self._urlencoded_form(body, content_type)
        duplicates = sorted(
            name
            for name, items in parsed.items()
            if len(items) != 1 and not (repeated_cards and name == "cards")
        )
        if duplicates:
            if "declaration_form" in parsed or "declaration_selection" in parsed:
                from .compact_declaration_form import form_error
                raise form_error("duplicate", duplicates[0])
            raise ValueError(f"Form fields must not repeat: {', '.join(duplicates)}.")
        return {
            name: items if repeated_cards and name == "cards" and len(items) > 1 else items[0]
            for name, items in parsed.items()
        }

    def _text_form(self, body: bytes, content_type: str) -> dict[str, str]:
        values = self._flat_form(body, content_type)
        if any(type(value) is not str for value in values.values()):
            raise ValueError("Form fields must contain text.")
        return {name: str(value) for name, value in values.items()}

    def _send_json(self, status: int, value: object) -> None:
        content = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("ascii")
        self._send_bytes(
            status,
            content,
            content_type="application/json; charset=utf-8",
        )

    @staticmethod
    def _form_integer(
        values: dict[str, str],
        name: str,
        *,
        minimum: int | None = None,
    ) -> int:
        raw = values.get(name)
        if raw is None or not re.fullmatch(r"-?[0-9]+", raw):
            raise ValueError(f"{name} must be an integer.")
        value = int(raw)
        if minimum is not None and value < minimum:
            raise ValueError(f"{name} must be at least {minimum}.")
        return value

    @staticmethod
    def _exact_fields(values: dict[str, str], fields: set[str]) -> None:
        missing = sorted(fields - set(values))
        unknown = sorted(set(values) - fields)
        if missing:
            raise ValueError(f"Form is missing required fields: {missing}.")
        if unknown:
            raise ValueError(f"Form has unsupported fields: {unknown}.")

    def _read_unsupported_body(self) -> None:
        _body, content_type = self._read_body()
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type != "application/x-www-form-urlencoded":
            raise TypeError("Content-Type is not supported.")

    def _urlencoded_form(self, body: bytes, content_type: str) -> dict[str, list[str]]:
        media_type, separator, parameters = content_type.partition(";")
        if media_type.strip().lower() != "application/x-www-form-urlencoded":
            raise TypeError("Content-Type is not supported.")
        if separator and parameters.strip().lower() not in {"charset=utf-8", 'charset="utf-8"'}:
            raise TypeError("Content-Type is not supported.")
        if body.startswith(b"\xef\xbb\xbf"):
            raise ValueError("Form data must not contain a UTF-8 BOM.")
        try:
            text = body.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError("Form data must be valid UTF-8.") from error
        if _PERCENT_ESCAPE.search(text):
            raise ValueError("Form data contains an invalid percent escape.")
        try:
            values = parse_qs(
                text,
                keep_blank_values=True,
                strict_parsing=True,
                max_num_fields=256,
                encoding="utf-8",
                errors="strict",
            )
        except (UnicodeDecodeError, ValueError) as error:
            raise ValueError("Form data is malformed.") from error
        raw_instance = values.pop("_frontend_form_instance", None)
        if raw_instance is not None:
            if (
                len(raw_instance) != 1
                or not raw_instance[0].isascii()
                or not raw_instance[0].isdecimal()
                or int(raw_instance[0]) > 2048
            ):
                raise ValueError("The submitted form instance is invalid.")
            self._current_form_instance = int(raw_instance[0])
        return values

    def _revision(self, values: dict[str, list[str]]) -> int:
        raw = values.pop("revision", None)
        if raw is None or len(raw) != 1 or not raw[0].isascii() or not raw[0].isdecimal():
            raise ValueError("revision must appear exactly once as a non-negative integer.")
        if len(raw[0]) > 1 and raw[0].startswith("0"):
            raise ValueError("revision must not contain leading zeroes.")
        return int(raw[0])

    def _clear_redirect_feedback(self) -> None:
        definition = getattr(self, "_current_form_definition", None)
        if type(definition) is FrontendFormDefinitionV1:
            with self.server.app_context.lock:
                retained = None
                if definition.form_key in {"match.recovery.select", "match.recovery.preview"}:
                    retained = self.server.app_context.form_feedback.current(
                        "matches",
                        active_identity=self.server.app_context.managed_stateful.active_match,
                    )
                if retained is None or retained.form_key not in {
                        "match.operation.append_plays", "match.cards.append_plays"}:
                    self.server.app_context.form_feedback.clear(
                        definition.active_context_requirement or "profile"
                    )

    def _redirect(self, location: str, *, clear_feedback: bool = True) -> None:
        editor_return = getattr(self, "_native_editor_return", None)
        if editor_return is not None:
            self._native_editor_return = None
            try:
                editor_return.apply(self.server.app_context)
            except DeclarationConflict:
                self._send_common_error(HTTPStatus.CONFLICT)
                return
            location = location.partition("#")[0] + editor_return.anchor
        if clear_feedback:
            self._clear_redirect_feedback()
        self._send_text(
            HTTPStatus.SEE_OTHER,
            "",
            extra_headers=(("Location", location),),
        )

    def _feedback_identity(
        self,
        definition: FrontendFormDefinitionV1,
    ) -> object | None:
        if definition.active_context_requirement == "automatic":
            return self.server.app_context.automatic_learning_ui
        if definition.originating_page == DELETION_PAGE:
            from .recording_deletion import current_deletion_preview
            return current_deletion_preview(self.server.app_context)
        if definition.originating_page not in {
            "/sessions/current",
            "/matches/current",
            "/matches/whole-review",
            "/learning/current",
        }:
            return None
        with self.server.app_context.lock:
            managed = self.server.app_context.managed_stateful
            if definition.active_context_requirement == "sessions":
                return managed.active_session
            if definition.active_context_requirement == "matches":
                return managed.active_match
            if definition.active_context_requirement == "learning":
                return managed.active_learning
        return None

    def _apply_retained_feedback(
        self,
        rendered: str,
        *,
        families: tuple[str, ...],
        active_identity: object | None,
        last_valid_result_retained: bool = False,
    ) -> str:
        locale = self._frontend_state().locale
        with self.server.app_context.lock:
            retained = tuple(
                self.server.app_context.form_feedback.current(
                    family,
                    active_identity=(
                        active_identity if family in {"sessions", "matches", "learning", "deletion"}
                        else None
                    ),
                )
                for family in families
            )
        for state in retained:
            if state is None:
                continue
            definition = get_frontend_form_by_key_v1(state.form_key)
            if state.form_key.endswith((".prepare.discards", ".prepare.skat_cards")):
                # The native return carried edits made *after* this rejection.
                # Retain its localized explanation without restoring the older cards.
                draft = active_identity.pickup_draft
                if draft and draft.prior_error is state:
                    state = replace(state, safe_visible_values=FormValuesV1())
            definition, state = bridge_independent_evidence_feedback(
                active_identity, definition, state)
            card_details = None
            match_evidence_details = None
            match_feedback = state.validation_issues[0].match_evidence_feedback
            if match_feedback is not None and active_identity is not None:
                from .match_evidence_feedback import resolve_match_evidence_feedback

                with active_identity.capture.lock:
                    with self.server.app_context.lock:
                        current = self.server.app_context.managed_stateful.active_match
                    if current is active_identity:
                        match_evidence_details = resolve_match_evidence_feedback(
                            active_identity, match_feedback, locale)
            if definition.action_route in {"/sessions/cards", "/sessions/play"}:
                from .card_entry_http import resolve_session_card_feedback
                feedback = state.validation_issues[0].session_card_feedback
                if feedback is not None and active_identity is not None:
                    with active_identity.lock:
                        with self.server.app_context.lock:
                            current = self.server.app_context.managed_stateful.active_session
                        if current is active_identity:
                            try:
                                card_details = resolve_session_card_feedback(
                                    active_identity, feedback, locale)
                            except Exception:
                                # Explanation is optional; rejection remains renderable.
                                card_details = None
            rendered = apply_validation_feedback_to_html_v1(
                rendered,
                definition,
                state,
                locale=locale,
                last_valid_result_retained=last_valid_result_retained,
                session_card_details=card_details,
                match_evidence_details=match_evidence_details,
            )
        return rendered

    def _prepare_form_submission(
        self,
        path: str,
        body: bytes,
        content_type: str,
    ) -> None:
        media_type = content_type.split(";", 1)[0].strip().lower()
        self._preselect_shared_form(body[:16_384], content_type)
        preselected = getattr(self, "_current_form_definition", None)
        definition = (
            preselected
            if type(preselected) is FrontendFormDefinitionV1 and preselected.action_route == path
            else None
        )
        safe_values = FormValuesV1()
        route_definition_count = sum(
            definition.action_route == path for definition in FRONTEND_FORM_REGISTRY
        )
        registered_media_type = media_type if route_definition_count > 1 else None
        if media_type == "application/x-www-form-urlencoded":
            parsed = self._urlencoded_form(body, content_type)
            flattened = {name: values[0] for name, values in parsed.items() if len(values) == 1}
            if path in DELETION_POST_ROUTES:
                self._submitted_deletion_selection = flattened.get("deletion_selection")
            if (path == FRONTEND_LANGUAGE_ACTION_ROUTE
                    and is_safe_frontend_return_path_v1(flattened.get("return_to"))):
                self._profile_action_return_to = flattened["return_to"]
            definition = resolve_frontend_form_v1(
                path,
                flattened,
                media_type=registered_media_type,
            )
            if path in {"/matches/api/v1/analysis", "/matches/review-whole-game",
                        MATCH_DECISION_SELECTION_ROUTE}:
                self._match_review_return = True
            safe_values = capture_safe_submitted_values_v1(definition, parsed)
            if definition.form_key == "match.transfer_report":
                report_ids = parsed.get("report_id", [])
                if len(report_ids) == 1 and re.fullmatch(r"[0-9a-f]{64}", report_ids[0]):
                    self._current_match_report_id = report_ids[0]
        elif media_type == "multipart/form-data" and path == "/learning/api/v1/operations":
            upload = parse_learning_corpus_multipart_upload_v1(
                body,
                content_type=content_type,
            )
            definition = resolve_frontend_form_v1(
                path,
                upload.fields,
                media_type=registered_media_type,
            )
            safe_values = capture_safe_submitted_values_v1(definition, upload.fields)
        if definition is None:
            self._current_form_definition = None
            self._current_safe_values = safe_values
            return
        self._current_form_definition = definition
        self._current_safe_values = safe_values

    def _retain_form_feedback(
        self,
        definition: FrontendFormDefinitionV1,
        *,
        issues: tuple[FrontendValidationIssueV1, ...],
        status: int,
    ) -> None:
        if getattr(getattr(self, "_submitted_active", None), "retired", False):
            return
        if definition.action_route == LEARNING_ADD_ROUTE:
            with self.server.app_context.lock:
                if (getattr(self, "_submitted_active", None) is not None
                        and self.server.app_context.managed_stateful.active_learning
                        is not self._submitted_active):
                    return
        family = definition.active_context_requirement or "profile"
        active_identity = self._feedback_identity(definition)
        if family in {"sessions", "matches", "learning"} and not definition.form_key.startswith(
                "session.correction."):
            with self.server.app_context.lock:
                attribute = {"sessions": "active_session", "matches": "active_match",
                             "learning": "active_learning"}[family]
                target = active_identity or getattr(self.server.app_context.managed_stateful,
                                                     attribute)
            if target is not None:
                with feedback_lock(target):
                    target.operation_feedback.begin()
        with self.server.app_context.lock:
            if definition.form_key in {"profile.player_add", "profile.player_update"}:
                safe = getattr(self, "_current_safe_values", FormValuesV1())
                self.server.app_context.settings_editor = SettingsEditorV1(
                    "edit", safe.singular("player_handle") or "")
            generation = self.server.app_context.form_feedback.next_generation()
            state = FrontendSubmittedFormStateV1(
                contract_version=FRONTEND_VALIDATION_PRESERVATION_VERSION,
                form_key=definition.form_key,
                originating_route=definition.action_route,
                active_family_binding=family,
                review_wizard_step=definition.wizard_step,
                form_instance=getattr(self, "_current_form_instance", None),
                safe_visible_values=getattr(
                    self,
                    "_current_safe_values",
                    FormValuesV1(),
                ),
                validation_issues=issues,
                status="conflict" if status == HTTPStatus.CONFLICT else "invalid",
                feedback_generation=generation,
            )
            self.server.app_context.form_feedback.retain(
                family,
                state,
                active_identity=active_identity,
            )

    def _render_rejected_form(
        self,
        definition: FrontendFormDefinitionV1,
        *,
        status: int,
    ) -> None:
        page = definition.originating_page
        if page == "/cent":
            from .cent_entry import render_entry
            render_entry(self, status=status)
            return
        if page == AUTOMATIC_PAGE:
            from .automatic_learning_http import recovery
            recovery(self, status=status)
            return
        if page == DELETION_PAGE:
            render_deletion_page(self, status=status)
            return
        if page == RECORDED_REVIEW_ROUTE:
            self._recorded_review_page(status=status)
            return
        if definition.active_context_requirement in {"profile", "local_settings"}:
            page = getattr(self, "_profile_action_return_to", page)
        if page == "/sessions":
            self._managed_category_page("sessions", status=status)
            return
        if page == "/matches":
            self._managed_category_page("matches", status=status)
            return
        if page == "/learning":
            self._managed_category_page("corpora", status=status)
            return
        if page in APP_ROUTE_PATHS:
            self._page(page, status=status)
            return
        if page == "/sessions/current":
            try:
                self._session_page(status=status)
            except KeyError:
                self._managed_category_page("sessions", status=status)
            return
        if page == "/matches/new":
            self._match_creation_page(status=status)
            return
        if page == "/matches/current":
            try:
                active = self._active_match()
                report_id = getattr(self, "_current_match_report_id", None)
                if definition.form_key == "match.review_whole_game":
                    with active.capture.lock:
                        previous = next((
                            item for item in reversed(active.capture.report_store.list())
                            if item.report_kind == "decision_analysis"
                            and item.match_position == active.selected_position
                            and item.decision_index == active.selected_review_decision
                            and item.value.status == "executed"
                            and item.value.options.recommendation_method == "whole_game_rollout"
                            and item.value.result.document["whole_game_rollout_result"][
                                "status"] == "complete"), None)
                        report_id = None if previous is None else previous.report_id
                if (definition.form_key in {"match.transfer_report", "match.review_whole_game",
                                            "match.select_decision"}
                        and report_id is not None):
                    report_status, report = get_unified_match_report_v1(active, report_id)
                    if report_status == "found" and report is not None:
                        self._match_page(
                            active,
                            position=report.match_position or 1,
                            report_id=report_id,
                            status=status,
                        )
                        return
                self._match_page(
                    active,
                    position=active.selected_position,
                    review=getattr(self, "_match_review_return", False),
                    status=status,
                )
            except KeyError:
                if getattr(self, "_match_review_return", False):
                    self._recorded_review_page(status=status)
                else:
                    self._managed_category_page("matches", status=status)
            return
        position_match = (_MATCH_POSITION_PATTERN.fullmatch(page)
                          or _MATCH_REVIEW_PATTERN.fullmatch(page))
        if position_match is not None:
            try:
                active = self._active_match()
            except KeyError:
                self._managed_category_page("matches", status=status)
                return
            self._match_page(
                active,
                position=active.selected_position,
                review=_MATCH_REVIEW_PATTERN.fullmatch(page) is not None,
                status=status,
            )
            return
        report_match = _MATCH_REPORT_PATTERN.fullmatch(page)
        if report_match is not None:
            try:
                active = self._active_match()
            except KeyError:
                self._language_conflict_page(page)
                return
            report_id = report_match.group(1)
            report_status, report = get_unified_match_report_v1(active, report_id)
            if report_status != "found" or report is None:
                self._language_conflict_page(page)
                return
            self._match_page(
                active,
                position=report.match_position or 1,
                report_id=report_id,
                status=status,
            )
            return
        if page == "/learning/current":
            try:
                self._learning_page(status=status)
            except (LanguageContextConflict, DebriefUnavailable):
                # Rejection rendering can itself lose its source; do not retry that page.
                self._language_conflict_page(page)
            except KeyError:
                self._managed_category_page("corpora", status=status)
            return
        self._send_common_error(status)

    def _reject_registered_form(
        self,
        error: Exception,
        *,
        status: int,
        issues: tuple[FrontendValidationIssueV1, ...] | None = None,
    ) -> bool:
        definition = getattr(self, "_current_form_definition", None)
        if type(definition) is not FrontendFormDefinitionV1:
            return False
        if definition.form_key.startswith("match.whole_review."):
            # Only dispatch can admit Start's exact source before retaining field errors.
            self._send_common_error(status)
            return True
        if isinstance(error, LanguageContextConflict):
            route = getattr(self, "_profile_action_return_to", "")
            if (route == "/learning" or batch_page(route) or session_batch_routes.review_page(route)
                    or PICKUP_OPERATION_PAGE.fullmatch(route)
                    or session_batch_routes.ORIGIN.fullmatch(route)
                    or WHOLE_MATCH_ORIGIN.fullmatch(route)
                    or automatic_html_route(route)):
                # A stale language form must not refresh or rebind these source-bound tasks.
                self._language_conflict_page(route)
                return True
        if definition.form_key.startswith("deletion."):
            from .recording_deletion import current_deletion_preview
            pending = current_deletion_preview(self.server.app_context)
            if pending is not None and pending.selection != getattr(
                    self, "_submitted_deletion_selection", None):
                render_foreign_deletion_error(self, deletion_error_key(error, status), status)
                return True
            issues = (FrontendValidationIssueV1(field_key=None,
                message_key="validation.deletion." + deletion_error_key(error, status)),)
        if (definition.form_key in {"session.review_whole_game", "match.review_whole_game"}
                and issues is None):
            issues = (recorded_rollout_feedback_v1(error, status=status,
                execution_started=getattr(self, "_rollout_execution_started", False)),)
        if definition.form_key == "session.review_decision" and issues is None:
            issues = (recorded_review_feedback_v1(error, status=status),)
        if definition.form_key == "recordings.open" and issues is None:
            key = ("file" if isinstance(error, RecordingOpenConflict) and error.reason == "file"
                   else "stale" if status == HTTPStatus.CONFLICT else "invalid")
            issues = (FrontendValidationIssueV1(
                field_key=None, message_key=f"validation.recordings.{key}"),)
        if (isinstance(error, RecordingOpenConflict)
                and (definition.form_key.startswith("match.analysis.")
                     or definition.form_key in {
                         "match.review_whole_game", "match.select_decision"})):
            issues = (FrontendValidationIssueV1(field_key=None,
                message_key="validation.recordings.match_file" if error.reason == "file"
                else "validation.message.stale"),)
        if isinstance(error, MatchDecisionSelectionConflict):
            issues = (FrontendValidationIssueV1(field_key=None,
                message_key="validation.match_selection.unapplied"),)
        if isinstance(error, LanguageContextConflict):
            message = ("validation.message.language_context_saved_conflict"
                       if getattr(self, "_language_profile_saved", False)
                       else "validation.message.language_context_conflict")
            issues = (FrontendValidationIssueV1(
                field_key=None, message_key=message),)
        if (issues is None
                and definition.form_key == "learning.operation.import_strategy_teacher_report"):
            from .learning_report_feedback import report_file_validation_issues

            issues = report_file_validation_issues(error, status=status)
        if issues is None:
            if status in {
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            }:
                issues = upload_validation_issues_v1(definition, status=status)
            elif definition.file_reselection_behavior == "required" and not isinstance(
                error, SkatMindWorkflowError
            ):
                issues = upload_validation_issues_v1(definition, status=status)
            else:
                issues = map_frontend_exception_v1(
                    error,
                    definition,
                    status=status,
                )
                if definition.file_reselection_behavior == "required":
                    issues += upload_validation_issues_v1(
                        definition,
                        status=status,
                    )[-1:]
        if self._publish_form_rejection(definition, issues, status):
            self._render_rejected_form(definition, status=status)
        return True

    def _publish_form_rejection(self, definition, issues, status):
        owner = getattr(self, "_match_analysis_owner", None)
        if owner is not None:
            app = self.server.app_context
            with owner.active.capture.lock, app.lock:
                if owner.current(app):
                    self._retain_form_feedback(definition, issues=issues, status=status)
                    return True
            # Do not enter the Match renderer or wait for a newer page's lifecycle lock.
            self._rendered_language_source = None
            self._send_common_error(HTTPStatus.CONFLICT)
            return False
        self._retain_form_feedback(definition, issues=issues, status=status)
        return True

    @staticmethod
    def _profile_generation_value(values: dict[str, str]) -> int:
        raw_generation = values.get("profile_generation", "")
        if (
            not raw_generation.isascii()
            or not raw_generation.isdecimal()
            or (len(raw_generation) > 1 and raw_generation.startswith("0"))
        ):
            raise ValueError("profile_generation must be a non-negative integer.")
        return int(raw_generation)

    def _profile_operation(self, path: str, body: bytes, content_type: str) -> None:
        values = self._text_form(body, content_type)
        if path == "/actions/profile/time-zone":
            self._profile_action_return_to = "/settings"
            self._exact_fields(values, {"profile_generation", "time_zone"})
            set_frontend_time_zone(self.server.app_context, time_zone=values["time_zone"] or None,
                expected_generation=self._profile_generation_value(values))
            self._redirect("/settings")
            return
        if (path.startswith("/actions/profile/players/")
                or path == FRONTEND_PROFILE_PREFERENCES_ACTION_ROUTE):
            self._profile_action_return_to = "/settings"
            generation = self._profile_generation_value(values)
            dispatch_settings_form_v1(self.server.app_context, path, values,
                generation=generation, entropy_source=secrets.token_bytes)
            self._redirect("/settings")
            return
        language_values = None
        language_page = None
        if path == FRONTEND_LANGUAGE_ACTION_ROUTE:
            fields = {"language", "profile_generation", "return_to"}
            return_to = values.get("return_to", "")
            if not is_safe_frontend_return_path_v1(return_to):
                raise ValueError("return_to must identify one safe rendered HTML path.")
            self._profile_action_return_to = return_to
            token = values.pop("_frontend_language_context", None)
            if token is not None:
                with self.server.app_context.lock:
                    language_page = self.server.app_context.language_context.submit(
                        token, return_to)
                validate_language_page_v1(self.server.app_context, language_page)
            if "_frontend_language_values" in values:
                if language_page is None:
                    raise ValueError("Presentation values require their rendered page binding.")
                language_values = parse_language_page_values_v1(
                    values.pop("_frontend_language_values"), manifest=language_page.manifest)
                if (language_values.view is not None
                        and language_values.view.focus != values.get("language")):
                    raise ValueError("Language view must match the intended language.")
            if language_page is not None:
                if language_values is None and language_page.native_match_draft is not None:
                    if monotonic() >= language_page.native_match_draft_deadline:
                        raise DeclarationDraftConflict()
                    language_values = language_page.native_match_draft
                language_page = replace(language_page, feedback=continue_operation_feedback(
                    language_page.feedback,
                    None if language_values is None else language_values.feedback_remaining_ms))
        elif path == FRONTEND_PROFILE_RESET_ACTION_ROUTE:
            fields = {"confirm_reset", "profile_generation", "return_to"}
            self._profile_action_return_to = "/settings"
            if values.get("return_to") != "/settings":
                raise ValueError("Use the explicit profile reset on Settings.")
            return_to = "/settings"
        elif path == FRONTEND_PROFILE_RECOMMENDED_RESET_ACTION_ROUTE:
            values.setdefault("confirm_recommended_reset", "")
            fields = {"confirm_recommended_reset", "profile_generation"}
            return_to = "/settings"
        elif path == FRONTEND_PROFILE_MANAGED_LABEL_ACTION_ROUTE:
            fields = {
                "managed_family",
                "managed_handle",
                "managed_generation",
                "display_name",
                "played_date",
                "profile_generation",
                "return_to",
            }
            return_to = values.get("return_to", "")
        else:
            raise RuntimeError("Profile action route dispatch is incomplete.")
        self._exact_fields(values, fields)
        if not is_safe_frontend_return_path_v1(return_to):
            raise ValueError("return_to must identify one safe rendered HTML path.")
        self._profile_action_return_to = return_to
        generation = self._profile_generation_value(values)

        if path == FRONTEND_LANGUAGE_ACTION_ROUTE:
            source = (capture_language_source_v1(self.server.app_context, return_to)
                      if language_page is None else language_page.source)
            validate_language_source_v1(self.server.app_context, source, check_files=True)
            with self.server.app_context.lock:
                profile = self.server.app_context.frontend_profile.document
                saved_generation = generation + int(
                    profile is None or profile.language != values["language"])
            set_frontend_language_v1(
                self.server.app_context,
                language=values["language"],
                expected_generation=generation,
            )
            self._request_frontend = None
            self._language_profile_saved = True
            validate_language_source_v1(self.server.app_context, source)
            with self.server.app_context.lock:
                if self.server.app_context.frontend_profile.generation != saved_generation:
                    raise LanguageContextConflict
                language_context = self.server.app_context.language_context
                language_context.pending = (
                    None if language_page is None else (language_page, language_values))
                language_context.pending_token = (
                    secrets.token_hex(32) if language_values is not None else None)
                language_context.pending_generation = saved_generation
                language_context.pending_route = return_to
                return_token = language_context.pending_token
        elif path == FRONTEND_PROFILE_RESET_ACTION_ROUTE:
            if values["confirm_reset"] != "on":
                raise ValueError("Profile reset requires explicit confirmation.")
            reset_frontend_profile_v1(
                self.server.app_context,
                expected_generation=generation,
            )
        elif path == FRONTEND_PROFILE_RECOMMENDED_RESET_ACTION_ROUTE:
            if values["confirm_recommended_reset"] != "on":
                raise ValueError("Recommended-default reset requires explicit confirmation.")
            reset_frontend_recommended_defaults_v1(
                self.server.app_context,
                expected_generation=generation,
            )
        elif path == FRONTEND_PROFILE_MANAGED_LABEL_ACTION_ROUTE:
            family = values["managed_family"]
            expected_return = {
                "sessions": "/sessions",
                "matches": "/matches",
                "corpora": "/learning",
            }.get(family)
            if return_to != expected_return:
                raise ValueError("Managed display-label return target is invalid.")
            managed_generation = self._form_integer(
                values,
                "managed_generation",
                minimum=1,
            )
            with self.server.app_context.lock:
                entry = self.server.app_context.managed_stateful.resolve(
                    family,
                    handle=values["managed_handle"],
                    generation=managed_generation,
                )
            product_id = entry.summary.semantic_product_id
            if product_id is None:
                raise ValueError("Only a valid managed Product may receive a display label.")
            played_date = values["played_date"].strip() or None
            set_managed_item_display_label_v1(
                self.server.app_context,
                label=ManagedItemDisplayLabelV1(
                    family=family,
                    product_id=product_id,
                    display_name=values["display_name"].strip(),
                    played_date=played_date,
                ),
                expected_generation=generation,
            )
            self._refresh_category(family)
        else:
            raise RuntimeError("Profile action route dispatch is incomplete.")
        with self.server.app_context.profile_lock:
            self.server.app_context.profile_redirect_return_to = return_to
        if path == FRONTEND_LANGUAGE_ACTION_ROUTE:
            location = language_return_location_v1(self.server.app_context, return_to)
            if return_token is not None:
                location += "?_language_return=" + return_token
            elif language_page and language_page.bid_draft:
                location = bid_draft_location(location, language_page.bid_draft)
            origin = WHOLE_MATCH_ORIGIN.fullmatch(return_to)
            if origin and origin["destination"] == "overview":
                location += "#game-" + origin["game"]
            self._redirect(location)
        else:
            self._redirect(return_to)

    def _download(self, path: str) -> None:
        if path in (REVIEW_REQUEST_DOWNLOAD_ROUTE_PATH, REVIEW_RESULT_DOWNLOAD_ROUTE_PATH):
            from .historical_review_retention import capture_manual_delivery
            from .saved_historical_reviews import recovery
            try:
                manual = capture_manual_delivery(self.server.app_context)
            except (OSError, ValueError, SkatMindError):
                recovery(self)
                return
            self._retained_delivery_guard = lambda: manual.validate_final(self.server.app_context)
            self._retained_delivery_recovery = lambda: recovery(self)
        with self.server.app_context.lock:
            if path == ANALYZE_REQUEST_DOWNLOAD_ROUTE_PATH:
                content = self.server.app_context.analyze_state.request_json_bytes
                filename = POSITION_REQUEST_DOWNLOAD_FILENAME
            elif path == ANALYZE_RESULT_DOWNLOAD_ROUTE_PATH:
                content = self.server.app_context.analyze_state.result_json_bytes
                filename = POSITION_RESULT_DOWNLOAD_FILENAME
            elif path == REVIEW_REQUEST_DOWNLOAD_ROUTE_PATH:
                content = self.server.app_context.review_state.request_json_bytes
                filename = REVIEW_REQUEST_DOWNLOAD_FILENAME
            else:
                content = self.server.app_context.review_state.result_json_bytes
                filename = REVIEW_RESULT_DOWNLOAD_FILENAME
        if content is None:
            self._error_page(HTTPStatus.NOT_FOUND, "Download unavailable", "Not found.")
            return
        self._send_bytes(
            HTTPStatus.OK,
            content,
            content_type="application/json; charset=utf-8",
            extra_headers=(("Content-Disposition", f'attachment; filename="{filename}"'),),
        )

    def _send_artifact(self, filename: str, content: bytes) -> None:
        if (
            not filename
            or not filename.isascii()
            or any(character in filename for character in '/\\"\r\n')
        ):
            raise ValueError("Artifact filename must be one safe ASCII basename.")
        self._send_bytes(
            HTTPStatus.OK,
            content,
            content_type="application/json; charset=utf-8",
            extra_headers=(("Content-Disposition", f'attachment; filename="{filename}"'),),
        )

    def _refresh_category(self, family: str):
        context = self.server.app_context
        with context.lock:
            root, generation, active_handle = context.managed_stateful.begin_refresh(family)
        discovery = discover_managed_items_v1(
            root,
            family=family,
            generation=generation,
            active_handle=active_handle,
        )
        with context.lock:
            profile = context.frontend_profile.document
        discovery = apply_managed_item_display_labels_v1(
            discovery,
            () if profile is None else profile.managed_item_display_labels,
        )
        with context.lock:
            if context.managed_stateful.publish_refresh(family, discovery):
                return discovery
            current = context.managed_stateful.discoveries.get(family)
        if current is None:
            raise RuntimeError("Managed discovery publication was superseded.")
        return current

    def _activate_session(self, active) -> None:
        with self.server.app_context.managed_stateful.session_lifecycle_lock:
            with active.lock:
                active.require_attached()
                require_recording_fresh_v1(active, "sessions")
            with self.server.app_context.lock:
                previous = self.server.app_context.managed_stateful.activate_session(active)
                invalidate_deletion_activation(self.server.app_context, previous, active)
            if previous is not None:
                with previous.lock:
                    previous.live.configure(None)
                    previous.clear_execution()

    def _activate_match(self, active) -> None:
        with self.server.app_context.managed_stateful.match_lifecycle_lock:
            with active.capture.lock:
                active.require_attached()
                require_recording_fresh_v1(active, "matches")
            with self.server.app_context.lock:
                previous = self.server.app_context.managed_stateful.activate_match(active)
                invalidate_deletion_activation(self.server.app_context, previous, active)
            if previous is not None:
                with previous.capture.lock:
                    previous.live.configure(None)
                    previous.capture.report_store.clear()
                    previous.recovery.clear()

    def _activate_learning(self, active) -> None:
        with self.server.app_context.managed_stateful.learning_lifecycle_lock:
            with self.server.app_context.lock:
                previous = self.server.app_context.managed_stateful.activate_learning(active)
                self.server.app_context.form_feedback.clear("matches")
            if previous is not None:
                previous.corpus.shutdown()

    def _active_session(self):
        with self.server.app_context.lock:
            active = self.server.app_context.managed_stateful.active_session
        if active is None:
            raise KeyError("No managed Session is active.")
        return active

    def _active_match(self):
        with self.server.app_context.lock:
            active = self.server.app_context.managed_stateful.active_match
        if active is None:
            raise KeyError("No managed Match is active.")
        return active

    def _active_learning(self):
        with self.server.app_context.lock:
            active = self.server.app_context.managed_stateful.active_learning
        if active is None:
            raise KeyError("No managed Learning Corpus is active.")
        return active

    def _bound_active(self, family: str, values: dict):
        submitted_handle = values.pop("managed_handle", None)
        with self.server.app_context.lock:
            managed = self.server.app_context.managed_stateful
            if family == "sessions":
                active = managed.active_session
            elif family == "matches":
                active = managed.active_match
            elif family == "corpora":
                active = managed.active_learning
            else:
                raise ValueError("family must identify one managed item family.")
            if active is None:
                raise StaleFrontendWorkflowRevisionError()
            if submitted_handle != active.handle:
                raise StaleFrontendWorkflowRevisionError
            self._submitted_active = active
        return active

    def _managed_category_page(
        self,
        family: str,
        *,
        status: int = HTTPStatus.OK,
        independent: bool = False,
    ) -> None:
        route = {
            "sessions": "/sessions",
            "matches": "/matches",
            "corpora": "/learning",
        }[family]
        discovery = None
        if getattr(self, "_profile_return_without_refresh", False):
            with self.server.app_context.lock:
                discovery = self.server.app_context.managed_stateful.discoveries.get(family)
        if discovery is None:
            discovery = self._refresh_category(family)
        return_route = "/learning/collections" if independent else route
        self._rendered_language_source = capture_language_source_v1(
            self.server.app_context, return_route)
        title = {
            "sessions": "Sessions",
            "matches": "Match capture",
            "corpora": "Learning & cross-game insights",
        }[family]
        with self.server.app_context.lock:
            profile_state = self.server.app_context.frontend_profile
            learning = self.server.app_context.managed_stateful.active_learning
        overview = (None if family != "corpora" or learning is None else
                    collection_scope(self.server.app_context, learning))
        if family == "corpora" and not independent:
            from .automatic_learning_http import send_landing
            from .rendering import _empty_state
            manual = render_managed_category_landing_v1(discovery.view,
                profile=profile_state.document, profile_generation=profile_state.generation,
                locale=self._frontend_state().locale,
                active_overview=(None if overview is None else (overview.owner.handle,
                    f"/learning/debrief/{overview.scope_id}/all")))
            if not discovery.view.items:
                manual = _empty_state("learning_collections", self._frontend_state()) + manual
            send_landing(self, manual, status=status)
            return
        self._content_page(
            route,
            return_to=return_route,
            title=title,
            content=deletion_notice(self.server.app_context, route, self._frontend_state().locale)
            + (saved_analyses_link(self._frontend_state().locale) if family == "matches" else
               session_links(self._frontend_state().locale) if family == "sessions" else "")
            + render_managed_category_landing_v1(
                discovery.view,
                profile=profile_state.document,
                profile_generation=profile_state.generation,
                locale=self._frontend_state().locale,
                setup=(current_seat_setup_v1(
                    self.server.app_context, family, profile_state.document)
                       if family == "sessions" else None),
                active_overview=(None if overview is None else
                                 (overview.owner.handle,
                                  f"/learning/debrief/{overview.scope_id}/all")),
            ),
            status=status,
            empty_state_key=(
                {
                    "sessions": "sessions",
                    "matches": "matches",
                    "corpora": "learning_collections",
                }[family]
                if not discovery.view.items
                else None
            ),
            feedback_family={
                "sessions": "sessions",
                "matches": "matches",
                "corpora": "learning",
            }[family],
            untranslated_workflow_body=False,
        )

    def _recorded_review_page(self, *, status=HTTPStatus.OK):
        context = self.server.app_context
        if status == HTTPStatus.OK:
            from .primary_tasks import retire_help
            retire_help(context, active_only=True)
        discoveries = {}
        for family in ("sessions", "matches"):
            with context.lock:
                retained = context.managed_stateful.discoveries.get(family)
            discoveries[family] = (retained if retained is not None and (
                getattr(self, "_profile_return_without_refresh", False) or status >= 400)
                else self._refresh_category(family))
        self._rendered_language_source = capture_language_source_v1(context, RECORDED_REVIEW_ROUTE)
        with context.lock:
            profile = context.frontend_profile.document
            session = context.managed_stateful.active_session
            match = context.managed_stateful.active_match
        sources = []
        if session is not None:
            sources.append(("sessions", session.handle, None))
        if match is not None:
            with match.capture.lock:
                sources.append(("matches", match.handle, match.selected_position))
        locale = self._frontend_state().locale
        from .cent_sources import review_memberships
        self._content_page(RECORDED_REVIEW_ROUTE, return_to=RECORDED_REVIEW_ROUTE,
            title=translate_frontend_message_v1(locale, "navigation.review"),
            content=deletion_notice(context, RECORDED_REVIEW_ROUTE, locale)
            + render_recorded_review_chooser_v1(discoveries, profile=profile,
                locale=locale, active_sources=tuple(sources),
                memberships=review_memberships(context, discoveries["sessions"], locale)),
            status=status,
            feedback_family="recordings", untranslated_workflow_body=False)

    def _session_page(self, *, status: int = HTTPStatus.OK, session_origin=None) -> None:
        self._session_page_return = True
        active = self._active_session()
        if active.review_page and status >= 400:
            from .session_batch_web import render
            render(self, active.review_page, status=status)
            return
        with active.lock:
            expire_changed_cent_advice(self.server.app_context, active)
            if active.declaration_correction.selected is not None:
                from .card_entry_http import CardEntryConflict, _fresh
                try:
                    _fresh(active, session=True)
                except CardEntryConflict:
                    active.declaration_correction.clear()
                    status = HTTPStatus.CONFLICT
                    self._retain_form_feedback(
                        get_frontend_form_by_key_v1("session.correction.select"),
                        issues=(FrontendValidationIssueV1(field_key=None,
                            message_key="validation.session.correction_file_changed"),),
                        status=status)
            if (active.recorded_review_source is not None
                    or active.rollout_review_source is not None):
                try:
                    require_recorded_review_file_fresh_v1(active)
                except RecordedDecisionReviewConflictError as error:
                    status = HTTPStatus.CONFLICT
                    self._retain_form_feedback(
                        get_frontend_form_by_key_v1("session.review_decision"),
                        issues=(recorded_review_feedback_v1(error, status=status),), status=status,
                    )
        notice = self._take_creation_notice("sessions")
        with self.server.app_context.lock:
            profile = self.server.app_context.frontend_profile.document
        locale = self._frontend_state().locale
        self._rendered_language_source = capture_language_source_v1(
            self.server.app_context, "/sessions/current")
        with active.lock:
            self._operation_feedback_delivery = (active, "session", feedback_source(active),
                bool(notice) or active.last_operation is not None
                and active.last_operation.status in {
                    "partial", "rejected", "unavailable", "conflict", "stale"})
            if active.declaration_correction.selected is not None:
                self._operation_feedback_delivery = None
        from .cent_sources import member_label
        from .session_evidence_retention import session_delivery_guard
        from .session_learning_rendering import session_receipt

        member = member_label(self.server.app_context, active, locale)
        with active.lock:
            self._retained_delivery_guard = live_delivery_guard(
                self.server.app_context, active,
                session_delivery_guard(self.server.app_context, active,
                    archive_guard=session_origin.validate if session_origin else None))
            event = render_event_context(self.server.app_context, active, "sessions", locale)
            session_body = event.score + session_receipt(active, locale, include_links=False)
            session_body += render_task_first_session_v1(
                active, app_context=self.server.app_context, locale=locale,
                event_setup=event.setup, event_archive=event.archive,
                saved_links=session_links(locale),
                show_operation_notice=status < HTTPStatus.BAD_REQUEST,
                game_label=managed_name(locale, profile, "sessions", active.state.session_id),
                pickup_context=member, bid_draft=self._bid_value(active, session=True))
        compact_cent = '<!-- completion-accounting -->' in session_body
        accounting = render_accounting(self.server.app_context, active, "sessions", locale,
                                       compact=compact_cent)
        if compact_cent:
            session_body = session_body.replace('<!-- completion-accounting -->', accounting, 1)
        elif '<!-- completion-context -->' in session_body:
            session_body = session_body.replace('<!-- completion-context -->', accounting, 1)
        else:
            session_body += accounting
        self._content_page(
            "/sessions",
            return_to="/sessions/current",
            title=managed_name(locale, profile, "sessions", active.state.session_id),
            content=(f'<p class="cent-membership">{escape(member)}</p>' if member else '')
            + notice + session_body,
            status=status,
            feedback_family="sessions",
            feedback_identity=active,
            last_valid_result_retained=(
                active.execution is not None or active.rollout_execution is not None),
            untranslated_workflow_body=False,
        )

    def _match_page(self, active, **options):
        try:
            with self.server.app_context.managed_stateful.match_lifecycle_lock:
                with self.server.app_context.lock:
                    if self.server.app_context.managed_stateful.active_match is not active:
                        raise LanguageContextConflict
                self._render_match_page(active, **options)
        except LanguageContextConflict:
            if getattr(self, "_match_analysis_owner", None) is None:
                raise
            self._rendered_language_source = None
            self._send_common_error(HTTPStatus.CONFLICT)

    def _require_analysis_page_owner(self, active):
        # Called under Capture. A rejection may have waited for the lifecycle
        # lock after publishing feedback, or lost its attempt during rendering.
        owner = getattr(self, "_match_analysis_owner", None)
        if owner is not None:
            with self.server.app_context.lock:
                if owner.active is not active or not owner.current(self.server.app_context):
                    raise LanguageContextConflict

    def _render_match_page(
        self,
        active,
        *,
        position: int,
        report_id: str | None = None,
        status: int = HTTPStatus.OK,
        error_notice: str | None = None,
        operation_notice: str | None = None,
        operation_notice_kind: str = "info",
        review: bool = False,
        debrief_evidence=None,
        match_origin=None,
        report_origin=None,
    ) -> None:
        review = review or report_id is not None
        self._match_review_return = review
        self._match_page_return = position if report_id is None else None
        origin_decision = (int(match_origin["play"]) if match_origin is not None
                           and review and match_origin["play"].isdigit() else None)
        with active.capture.lock:
            self._require_analysis_page_owner(active)
            if report_origin is not None:
                require_report_return(self.server.app_context, active, report_origin)
            if source := self.headers.get("X-Pickup-Source"):
                from .pickup_recording import pickup_binding
                if position != active.selected_position or source != pickup_binding(active, False):
                    raise DeclarationConflict()
            if match_origin is not None:
                from .whole_match_web import require_origin
                require_origin(self.server.app_context, match_origin)
            if debrief_evidence is not None:
                from .debrief_frontend import require_evidence_recording

                require_evidence_recording(active, debrief_evidence)
            if active.selected_position != position:
                if self._bid_draft:
                    raise DeclarationConflict()
                with self.server.app_context.lock:
                    self.server.app_context.form_feedback.clear("matches")
            select_unified_match_position_v1(active, position)
            if review and active.live.effort is not None:
                active.live.configure(None)
            expire_changed_match_live(active, self.server.app_context)
            if debrief_evidence is not None:
                apply_match_decision_selection(active, debrief_evidence.report.decision_index)
            elif origin_decision is not None and (
                    active.selected_review_decision != origin_decision
                    or not active.review_selection_native_ready or active.review_selection_pending):
                apply_match_decision_selection(active, origin_decision)
            if active.capture.report_store.list():
                try:
                    require_recording_fresh_v1(active, "matches")
                except RecordingOpenConflict:
                    active.capture.report_store.clear()
                    report_id = None
                    status = HTTPStatus.CONFLICT
                    self._retain_form_feedback(
                        get_frontend_form_by_key_v1("match.analysis.analyze_decision"),
                        issues=(FrontendValidationIssueV1(field_key=None,
                            message_key="validation.recordings.match_file"),), status=status)
        return_to = (f"/matches/{'review' if review else 'position'}/{position}"
                     if report_id is None
                     else f"/matches/reports/{report_id}")
        self._rendered_language_source = capture_language_source_v1(
            self.server.app_context, return_to)
        with active.capture.lock:
            self._require_analysis_page_owner(active)
            # A concurrent navigation may have moved selection since language capture.
            # Keep the page, recovery actions and Card bindings on the same Game.
            if (match_origin is not None or report_origin is not None) and (
                    active.selected_position != position):
                # The checked handoff already selected its game. Do not undo a later selection.
                raise RecordingOpenConflict()
            if origin_decision is not None and active.selected_review_decision != origin_decision:
                raise RecordingOpenConflict()
            if debrief_evidence is not None:
                require_evidence_recording(active, debrief_evidence)
                if active.selected_review_decision != debrief_evidence.report.decision_index:
                    raise LanguageContextConflict
            select_unified_match_position_v1(active, position)
            view = project_task_first_match_v1(active.workspace, selected_position=position)
            state = build_task_first_match_page_state_v1(active, view, report_id=report_id)
            if state["selected_report"] is not None:
                state["report_returns"] = report_returns(active, report_id, position)
            if (not review and state["game"] is not None
                    and self.server.app_context.recording_task != "/record-after"):
                state["live"] = replace(active.live)
                game = active.workspace.slots[position - 1].observed_game
                if game.declaration:
                    from skatmind.recorded_completion import RecordingBoundary

                    from .completion_recording import observation_binding
                    state["completion_boundary"] = RecordingBoundary.match(
                        game, view.selected.recording_rule_end)
                    state["observation_binding"] = observation_binding(active, False)
                state["live_bindings"] = {route: match_live_binding(active, route)
                                          for route in MATCH_LIVE_ROUTES}
                self._retained_delivery_guard = match_live_delivery_guard(
                    self.server.app_context, active)
            if review:
                from .pickup_review import review_form
                state["analysis_effort"] = effort_preferences(
                    self.server.app_context.frontend_profile.document).analysis_effort
                state["pickup_review"] = review_form(self.server.app_context, active,
                    self._frontend_state().locale, state["analysis_effort"], session=False)
                state["rollout_form"] = project_match_rollout_form(
                    active, state["decision_preparation"], default_effort=state["analysis_effort"])
                state["decision_source_scope"] = match_decision_source_scope(active)
                state["decision_selection_context"] = match_decision_selection_binding(
                    active, return_to)
                state["decision_selection_return"] = return_to
            notice = active.rollout_notice
            if notice is not None and (notice[1] != active.capture.report_store.generation
                    or notice[0].workspace_revision != active.workspace.revision
                    or notice[0].match_position != position):
                notice = None
            state["rollout_notice"] = None if notice is None else notice[0].value
            if review:
                state["review_binding"] = match_review_binding_v1(active)
            card_bindings = {operation: match_card_binding(active, operation)
                             for operation in MATCH_CARD_OPERATIONS}
            state["declaration_bindings"] = {marker: declaration_binding(active, marker)
                for marker in ("match-declaration", "match-clear")}
            if not review:
                locale = self._frontend_state().locale
                event = render_event_context(self.server.app_context, active, "matches", locale)
                slot = active.workspace.slots[position - 1]
                if slot.slot_kind in ("empty", "result_only"):
                    state["result_binding"] = match_review_binding_v1(active)
                state["bidding"] = slot.bidding
                state["bidding_binding"] = bidding_binding(active, False)
                state["bid_draft"] = self._bid_value(active, session=False)
                auction_game = slot.observed_game or slot.passed_game
                if auction_game and not auction_game.declaration and not slot.picked_up:
                    from skatmind.auction_decision import auction_phase
                    from skatmind.bidding import replay_bidding

                    seats = tuple(p.player_id for p in auction_game.players)
                    state["auction_phase"] = auction_phase(
                        seats, auction_game.perspective_player_id, slot.bidding,
                        auction_game.perspective_initial_hand)
                    actor = auction_game.perspective_player_id
                    winner = winner_turn(seats, actor, slot.bidding)
                    if "live" in state and winner:
                        from .pickup_recording import pickup_binding
                        binding = state["bidding_binding"]
                        draft = current_draft(active, binding)
                        state["hand_view"] = hand_view(binding, draft)
                        state["hand_draft"] = draft if draft and draft.opened else None
                        state["winner"] = winner
                        state["pickup_selection"] = pickup_binding(active, False)
                    if ("live" in state and actor and event.score_for != (position, actor)
                            and (winner or replay_bidding(seats, slot.bidding).actor is not None)):
                        state["bidding_score"] = match_bidding_score(
                            self.server.app_context, active, auction_game.perspective_player_id)
                number = translate_frontend_message_v1(locale, "accounting.game_number",
                                                        number=position)
                if "hand_view" not in state:
                    match_preparation(self.server.app_context, active, state, locale, number,
                                      score_for=event.score_for)
            draft = None
            draft_conflict = False
            if not review:
                try:
                    draft = take_recording_draft(self, active)
                except DeclarationDraftConflict:
                    draft_conflict = True
                    status = HTTPStatus.CONFLICT
            state["local_time_context"] = local_time_context(
                self.server.app_context, active, "match-metadata")
            result = active.last_result
            transfer_notice = active.transfer_notice
            transfer_feedback_key = active.transfer_feedback_key
            active.transfer_notice = None
            recovery = None if review else render_match_recovery(
                active, self._frontend_state().locale,
                                              recording_selections(active),
                                               progress=state["recorded_progress"])
            # Analysis rejection already retired its own receipt. A suppressed
            # review must not take a subsequent operation's pending receipt.
            if self._match_analysis_owner is None:
                self._operation_feedback_delivery = (active, "match", feedback_source(active),
                    review or transfer_notice is not None or operation_notice is not None
                    or error_notice is not None or active.recovery.diagnostic is not None
                    or state["recorded_progress"] is not None
                    and state["recorded_progress"].warning is not None)
        notice = (
            operation_notice
            or error_notice
            or (result.message if result is not None and result.status in {
                "revision_conflict", "persistence_conflict", "reloaded"} else None)
        )
        if status >= HTTPStatus.BAD_REQUEST:
            notice = None
        notice_kind = (
            operation_notice_kind
            if operation_notice is not None
            else "info"
            if transfer_notice is not None
            else "error"
            if error_notice is not None
            else "warning"
            if result is not None and result.http_status == HTTPStatus.CONFLICT
            else "info"
        )
        with self.server.app_context.lock:
            learning = self.server.app_context.managed_stateful.active_learning
            profile = self.server.app_context.frontend_profile.document
            feedback = self.server.app_context.form_feedback.current(
                "matches", active_identity=active)
        locale = self._frontend_state().locale
        title = managed_name(locale, profile, "matches", state["match"]["match_id"],
                             state["match"]["title"])
        state["display_name"] = title
        learning_state = None if learning is None else build_unified_learning_state_v1(learning)
        if state.get("rollout_report") is not None and state["rollout_report"].result.document[
                "whole_game_rollout_result"]["status"] == "complete":
            selected_report_id = state["selected_report"]["report_id"]
            scope = (None if learning is None else
                     collection_scope(self.server.app_context, learning))
            offers = (() if learning is None else available_reports(
                self.server.app_context, learning, report_id=selected_report_id))
            state["debrief_collection_actions"] = render_report_collection_actions(
                scope, offers, selected_report_id, locale, profile)
        transfer = render_task_first_transfer_v1(
            learning_state,
            source_handle=active.handle,
            source_id=state["match"]["match_id"],
            source_label=title,
            report_id=(report_id if state["selected_report"] is not None
                and state["selected_report"]["report_kind"] == "decision_analysis"
                and state["selected_report"]["details"]["status"] == "executed"
                and state.get("rollout_report") is None else None),
            target_handle=None if learning is None else learning.handle,
            target_label=None if learning is None else managed_name(
                locale, profile, "corpora", learning_state["corpus"]["corpus_id"]),
            locale=locale,
            show_feedback=(transfer_notice is not None or feedback is not None
                and feedback.form_key in {"match.transfer_workspace", "match.transfer_report"}),
            feedback_key=transfer_feedback_key if transfer_notice is not None else None,
        )
        with active.capture.lock:
            self._require_analysis_page_owner(active)
            creation_notice = self._take_creation_notice("matches")
            if creation_notice:
                active.operation_feedback.begin()
        if review:
            event = render_event_context(self.server.app_context, active, "matches", locale)
        body = creation_notice + (render_match_review_v1(
            state, view, managed_handle=active.handle, locale=locale,
            transfer=transfer, event_score=event.score) if review else render_task_first_match_v1(
            state, view,
            managed_handle=active.handle,
            transfer=transfer,
            locale=locale,
            recovery=recovery,
            card_bindings=card_bindings,
            event_score=event.score, event_setup=event.setup, event_archive=event.archive,
        ))
        body += render_accounting(self.server.app_context, active, "matches", locale)
        if review:
            body += saved_analyses_link(locale)
        receipt_id = report_id
        binding = active.rollout_evidence_binding
        if (binding is not None and state.get("rollout_notice") is binding.report.value
                and report_id == binding.display_report.report_id):
            receipt_id = binding.report.report_id
        if receipt_id is not None:
            feedback_html, self._retained_delivery_guard = live_retention_delivery(
                self.server.app_context, active, receipt_id, locale)
            body = feedback_html + body
        if draft is not None and not state.get("hand_draft"):
            self._native_declaration_values = draft
            from .validation_rendering import _FORM_BLOCK, _replace_safe_values

            body = _FORM_BLOCK.sub(lambda match: _replace_safe_values(match[0], draft)
                if 'id="match-recording-input"' in match[1] else match[0], body)
        if draft_conflict:
            body = body.replace('<!-- operation-feedback -->', '<p role="alert">'
                + escape(translate_frontend_message_v1(
                    locale, "validation.declaration.draft_conflict"))
                + '</p><!-- operation-feedback -->', 1)
        if notice is not None:
            key = ("task.operation.conflict" if notice_kind in {"warning", "error"}
                   else "task.operation.reloaded" if result is not None
                   and result.status == "reloaded" else "task.operation.rejected")
            message = ('<p role="status">'
                       + escape(translate_frontend_message_v1(locale, key)) + '</p>')
            body = body.replace('<!-- operation-feedback -->',
                                message + '<!-- operation-feedback -->', 1)
            if '<!-- operation-feedback -->' not in body:
                body = message + body
        if match_origin is not None or report_origin is not None:
            previous = getattr(self, "_retained_delivery_guard", None)

            def guard():
                if previous:
                    previous()
                with active.capture.lock:
                    if report_origin is not None:
                        require_report_return(self.server.app_context, active, report_origin)
                        if active.selected_position != position:
                            raise RecordingOpenConflict()
                    else:
                        require_origin(self.server.app_context, match_origin)
                    if (origin_decision is not None
                            and active.selected_review_decision != origin_decision):
                        raise RecordingOpenConflict()
            self._retained_delivery_guard = guard
        self._content_page(
            "/matches",
            return_to=return_to,
            title=title,
            content=body,
            status=status,
            feedback_family="matches",
            feedback_identity=active,
            last_valid_result_retained=report_id is not None,
            analysis=review,
            untranslated_workflow_body=False,
        )

    def _match_creation_page(self, *, status: int = HTTPStatus.OK) -> None:
        self._rendered_language_source = capture_language_source_v1(
            self.server.app_context, "/matches/new")
        with self.server.app_context.lock:
            profile_state = self.server.app_context.frontend_profile
        frontend = self._frontend_state()
        body = render_profile_driven_match_creation_v1(
            profile=profile_state.document,
            profile_generation=profile_state.generation,
            locale=frontend.locale,
            setup=current_seat_setup_v1(self.server.app_context, "matches", profile_state.document),
            time_context=local_time_context(self.server.app_context, None, "match-create"),
        )
        self._content_page(
            "/matches",
            return_to="/matches/new",
            title="Create a managed Match",
            content=body,
            status=status,
            feedback_family="matches",
            untranslated_workflow_body=False,
        )

    def _learning_page(
        self,
        *,
        status: int = HTTPStatus.OK,
        error_notice: str | None = None,
        initialize_discovery: bool = False,
        expected_active=None,
        prepared_scope=None,
    ) -> None:
        from skatmind.corpus_web.downloads import (
            LearningCorpusPreparedDownloadUnavailableError,
            require_learning_corpus_prepared_bundle_v1,
        )

        from .learning_outcome_navigation import current_learning_entry_outcome
        from .learning_result_projection import project_learning_result

        active = self._active_learning()
        if expected_active is not None and active is not expected_active:
            raise DebriefUnavailable("changed")
        if initialize_discovery:
            with self.server.app_context.managed_stateful.learning_lifecycle_lock:
                with self.server.app_context.lock:
                    missing = "matches" not in self.server.app_context.managed_stateful.discoveries
                if missing:
                    self._refresh_category("matches")
        route = ("/learning/current" if prepared_scope is None else
                 f"/learning/prepared/{prepared_scope.scope_id}")
        self._rendered_language_source = capture_language_source_v1(
            self.server.app_context, route)
        validate_language_source_v1(self.server.app_context,
            self._rendered_language_source, check_files=True)
        result = active.last_result
        notice = error_notice or (result.message if result is not None and result.status in {
            "revision_conflict", "persistence_conflict", "resolution_required",
            "source_changed", "reloaded"} else None)
        if status >= HTTPStatus.BAD_REQUEST:
            notice = None
        notice_kind = (
            "error"
            if error_notice is not None
            else "warning"
            if result is not None and result.http_status == HTTPStatus.CONFLICT
            else "info"
        )
        with self.server.app_context.lock:
            profile = self.server.app_context.frontend_profile.document
            discovery = self.server.app_context.managed_stateful.discoveries.get("matches")
            source_generation = self.server.app_context.managed_stateful.generations["matches"]
            feedback = self.server.app_context.form_feedback.current(
                "learning", active_identity=active)
        locale = self._frontend_state().locale
        with active.corpus.lock:
            entry_outcome = current_learning_entry_outcome(active)
            selection = (None if discovery is None else
                         learning_selection_v1(active, discovery, source_generation))
            self._operation_feedback_delivery = (active, "learning", feedback_source(active),
                                                  notice is not None)
        creation_notice = self._take_creation_notice("corpora")
        if creation_notice:
            with active.corpus.lock:
                active.operation_feedback.begin()
        with active.corpus.lock:
            state = build_unified_learning_state_v1(active)
            scope = collection_scope(self.server.app_context, active)
            result_display = None
            if state["prepared"] is not None:
                try:
                    bundle = require_learning_corpus_prepared_bundle_v1(active.corpus)
                except LearningCorpusPreparedDownloadUnavailableError as error:
                    raise DebriefUnavailable("changed") from error
                result_display = project_learning_result(bundle, scope.snapshots, state, locale,
                    profile=profile, recorded=() if discovery is None else discovery.view.items)
        try:
            prepared_location = prepared_result_location(self.server.app_context, active)
        except DebriefUnavailable:
            prepared_location = None
        self._debrief_overview_route = f"/learning/debrief/{scope.scope_id}/all"
        body = creation_notice + render_task_first_learning_v1(
            state,
            managed_handle=active.handle,
            locale=locale,
            profile=profile,
            recorded=() if discovery is None else discovery.view.items,
            learning_selection=selection,
            source_generation=source_generation,
            candidate_limit_reached=(discovery is not None
                                     and discovery.view.candidate_limit_reached),
            entry_outcome=entry_outcome,
            prepared_location=prepared_location,
            show_prepared=prepared_scope is not None,
            result_display=result_display,
            rejected_build=(feedback is not None
                and feedback.form_key == "learning.operation.prepare_learning_artifacts"),
            debrief=(render_debrief(scope, locale, profile=profile, heading=False,
                                   show_focuses=result_display is None)
                     if scope.sources or result_display is None else "")
                + render_available_reports(available_reports(self.server.app_context, active),
                                           active, locale, profile),
        )
        if notice is not None and entry_outcome is None:
            key = ("task.operation.conflict" if notice_kind in {"warning", "error"}
                   else "task.operation.reloaded" if result is not None
                   and result.status == "reloaded" else "feedback.transfer_resolution")
            body = ('<p role="status">' + escape(translate_frontend_message_v1(locale, key))
                    + '</p>') + body
        self._content_page(
            "/learning",
            return_to=route,
            title=overview_title(scope, locale, profile),
            content=body,
            status=status,
            feedback_family="learning",
            feedback_identity=active,
            last_valid_result_retained=active.corpus.prepared_artifacts is not None,
            untranslated_workflow_body=False,
        )

    def _stateful_download(self, path: str) -> bool:
        app = self.server.app_context
        if path == "/sessions/downloads/session.json":
            from .session_evidence_retention import session_delivery_guard

            active = self._active_session()
            with active.lock:
                self._retained_delivery_guard = session_delivery_guard(app, active)
                content = build_guided_session_persistence_download_v1(active)
            self._send_artifact("skatmind-managed-session.json", content)
            return True
        signed = SESSION_DOWNLOAD.fullmatch(path)
        rollout_request = _MATCH_ROLLOUT_REQUEST_PATTERN.fullmatch(path)
        report_source = _MATCH_REPORT_SOURCE_PATTERN.fullmatch(path)
        report = rollout_request or report_source or _MATCH_REPORT_JSON_PATTERN.fullmatch(path)
        if signed or path in _SESSION_DOWNLOAD_ROUTES or report:
            try:
                if report:
                    artifact = match_download(app, self._active_match(), report[1],
                        strategy_source=report_source is not None,
                        rollout_request=rollout_request is not None)
                else:
                    artifact = session_download(app, self._active_session(),
                        path.rsplit("/", 1)[1], signed[1] if signed else None)
            except (KeyError, RecordingOpenConflict):
                # Preserve the existing Match builder's missing-report and
                # recording-change feedback. Only signed Session URLs expire here.
                if not signed:
                    raise
                self._send_common_error(HTTPStatus.CONFLICT)
                return True
            except OSError:
                self._send_common_error(HTTPStatus.CONFLICT)
                return True
            filename, content, self._download_commit = artifact
            self._send_artifact(filename, content)
            return True
        if path in _MATCH_EXPORT_ROUTES:
            filename, content = build_unified_match_export_download_v1(
                self._active_match(),
                kind=_MATCH_EXPORT_ROUTES[path],
            )
            self._send_artifact(filename, content)
            return True
        if path == "/matches/downloads/workspace.json":
            self._send_artifact(
                "skatmind-managed-match.json",
                build_unified_match_workspace_download_v1(self._active_match()),
            )
            return True
        if bound := _prepared_download_route(path):
            scope_id, kind = bound
            app = self.server.app_context
            try:
                scope = resolve_prepared_scope(app, scope_id)
                with scope.owner.corpus.lock:
                    resolve_prepared_scope(app, scope_id)
                    download = build_unified_learning_download_v1(scope.owner, kind=kind)
                self._download_commit = prepared_download_commit(app, scope)
                self._send_artifact(download.filename, download.content)
            except (OSError, ValueError, SkatMindError):
                self._download_commit = None
                self._send_common_error(HTTPStatus.CONFLICT)
            return True
        if path in _LEARNING_DOWNLOAD_ROUTES:
            download = build_unified_learning_download_v1(
                self._active_learning(),
                kind=_LEARNING_DOWNLOAD_ROUTES[path],
            )
            self._send_artifact(download.filename, download.content)
            return True
        return False

    def _stateful_get(self, path: str) -> bool:
        if operation := PICKUP_OPERATION_PAGE.fullmatch(path):
            try:
                pickup_review.status_page(self, operation)
            except (RecordingOpenConflict, OSError, SkatMindError, ValueError):
                self._send_common_error(409)
            return True
        if path == "/cent":
            from .cent_entry import render_entry
            render_entry(self)
            return True
        if path in (MATCH_SCOPES, session_batch_routes.SCOPES):
            from .recorded_review_rendering import recording_scopes
            recording_scopes(self, path)
            return True
        if session := session_batch_routes.ORIGIN.fullmatch(path):
            from .session_batch_web import admit_return, render
            if not session["destination"]:
                return handle_saved_analysis_get(self, path, origin=session)
            with self.server.app_context.managed_stateful.session_lifecycle_lock:
                try:
                    navigation = admit_return(self.server.app_context, session)
                    if session["destination"] in ("overview", "review"):
                        render(self, (session_batch_routes.OVERVIEW
                            if session["destination"] == "overview" else
                            session_batch_routes.DECISIONS), navigation=navigation)
                    else:
                        navigation.row.active.review_page = None
                        self._session_page(session_origin=navigation)
                except (RecordingOpenConflict, OSError, ValueError, SkatMindError):
                    route = "/sessions/saved-analyses/" + session["token"]
                    locale = self._frontend_state().locale
                    self._content_page("/sessions", return_to=route, status=409, analysis=True,
                        title=translate_frontend_message_v1(locale, "batch.unavailable"),
                        content=f'<p><a href="{route}">'
                        + escape(translate_frontend_message_v1(locale, "saved_analysis.open"))
                        + '</a></p>', untranslated_workflow_body=False)
            return True
        if session_batch_routes.review_page(path) or session_batch_routes.WATCH.fullmatch(path):
            from .session_batch_web import render
            render(self, path)
            return True
        origin = WHOLE_MATCH_ORIGIN.fullmatch(path)
        if origin is not None:
            if origin["destination"]:
                from .whole_match_web import return_from_original
                return_from_original(self, origin)
            else:
                handle_saved_analysis_get(self, path, origin=origin)
            return True
        if watch := WATCH.fullmatch(path):
            from .whole_match_web import watch_run
            watch_run(self, watch)
            return True
        if batch_page(path):
            from .whole_match_web import dispatch
            dispatch(self, path)
            return True
        from .saved_historical_reviews import handle_get as historical_get
        if historical_get(self, path):
            return True
        from .automatic_learning_http import handle_get
        if handle_get(self, path):
            return True
        if handle_saved_analysis_get(self, path):
            return True
        prepared = LEARNING_PREPARED_PATTERN.fullmatch(path)
        if prepared is not None:
            try:
                scope = resolve_prepared_scope(self.server.app_context, prepared[1])
                self._learning_page(expected_active=scope.owner, prepared_scope=scope)
            except DebriefUnavailable:
                self._rendered_language_source = None
                self._error_page(HTTPStatus.CONFLICT, "Artifact unavailable",
                                 "Prepared sources changed.")
            return True
        if handle_debrief_get(self, path):
            return True
        if path == DELETION_PAGE:
            render_deletion_page(self)
            return True
        if path == RECORDED_REVIEW_ROUTE:
            self._recorded_review_page()
            return True
        review = _MATCH_REVIEW_PATTERN.fullmatch(path)
        if review is not None:
            try:
                active = self._active_match()
            except KeyError:
                self._retain_form_feedback(get_frontend_form_by_key_v1("recordings.open"),
                    issues=(FrontendValidationIssueV1(field_key=None,
                        message_key="validation.recordings.no_active"),),
                    status=HTTPStatus.CONFLICT)
                self._recorded_review_page(status=HTTPStatus.CONFLICT)
                return True
            self._match_page(active, position=int(review.group(1)), review=True)
            return True
        if path == "/sessions":
            self._managed_category_page("sessions")
            return True
        if path == "/matches":
            self._managed_category_page("matches")
            return True
        if path == "/learning":
            self._managed_category_page("corpora")
            return True
        if path == "/learning/collections":
            self._managed_category_page("corpora", independent=True)
            return True
        if path == "/sessions/current":
            active = self._active_session()
            if source := self.headers.get("X-Pickup-Source"):
                from .pickup_recording import pickup_binding
                with active.lock:
                    if active.review_page or source != pickup_binding(active, True):
                        raise DeclarationConflict()
            else:
                active.review_page = None
            self._session_page()
            return True
        if path == "/matches/new":
            self._match_creation_page()
            return True
        if path == "/matches/current":
            active = self._active_match()
            self._match_page(active, position=active.selected_position)
            return True
        if path == "/learning/current":
            self._learning_page(initialize_discovery=True)
            return True
        if path == LEARNING_REFRESH_ROUTE:
            self._active_learning()
            self._refresh_category("matches")
            self._redirect(LEARNING_ENTRY_LOCATION)
            return True
        if origin := REPORT_RETURN.fullmatch(path):
            try:
                self._match_page(self._active_match(), position=int(origin["game"]),
                                 report_origin=origin)
            except (KeyError, OSError, ValueError, RecordingOpenConflict, LanguageContextConflict,
                    SkatMindError):
                self._rendered_language_source = None
                self._retained_delivery_guard = None
                self._send_common_error(HTTPStatus.CONFLICT)
            return True
        position = _MATCH_POSITION_PATTERN.fullmatch(path)
        if position is not None:
            self._match_page(self._active_match(), position=int(position.group(1)))
            return True
        report_page = _MATCH_REPORT_PATTERN.fullmatch(path)
        if report_page is not None:
            try:
                active = self._active_match()
            except KeyError:
                self._recorded_review_page(status=HTTPStatus.NOT_FOUND)
                return True
            report_id = report_page.group(1)
            report_status, report = get_unified_match_report_v1(active, report_id)
            if report_status != "found" or report is None:
                missing_status = (HTTPStatus.CONFLICT if report_status == "stale"
                                  else HTTPStatus.NOT_FOUND)
                self._retain_form_feedback(
                    get_frontend_form_by_key_v1("match.analysis.analyze_decision"),
                    issues=(FrontendValidationIssueV1(field_key=None,
                        message_key="validation.recordings.report_missing"),),
                    status=missing_status)
                self._match_page(active, position=active.selected_position, review=True,
                                 status=missing_status)
                return True
            self._match_page(
                active,
                position=report.match_position or 1,
                report_id=report_id,
            )
            return True
        if path == "/matches/api/v1/state":
            active = self._active_match()
            self._send_json(HTTPStatus.OK, build_unified_match_state_v1(active))
            return True
        if path == "/learning/api/v1/state":
            self._send_json(
                HTTPStatus.OK,
                build_unified_learning_state_v1(self._active_learning()),
            )
            return True
        return self._stateful_download(path)

    def _bid_value(self, active, *, session):
        if self._bid_draft and self.server.app_context.recording_task == "/record-after":
            raise DeclarationConflict()
        # Enhanced language returns restore the registered exact-choice field. Render
        # its native submit label and both step links from that same validated value.
        if self._language_return and self._language_return[1]:
            page, overlay = self._language_return
            values = dict(overlay.forms).get(page.manifest.bid_choice_form)
            if values is not None and values.all("choice"):
                self._bid_draft = f"{bidding_binding(active, session)}.{values.singular('choice')}"
        return check_bid_draft(active, self._bid_draft, session=session)

    def _consume_profile_redirect_return(self, path: str) -> bool:
        self._profile_return_without_refresh = False
        if not is_safe_frontend_return_path_v1(path):
            return True
        token = getattr(self, "_language_return_token", None)
        with self.server.app_context.lock:
            language = self.server.app_context.language_context
            matching = language.pending_route == path and token == language.pending_token
            if matching:
                pending = language.pending
                generation = language.pending_generation
                language.pending = None
                language.pending_token = language.pending_route = None
                language.pending_generation = None
                self._language_return = pending
                self._language_profile_saved = True
                if generation != self.server.app_context.frontend_profile.generation:
                    raise LanguageContextConflict
                self._language_only_return = True
                self._language_return_generation = generation
            elif token is not None:
                # Used, mismatched or superseded delivery: ordinary navigation only.
                self._redirect(path)
                return False
            elif language.pending_token is not None:
                return True
        with self.server.app_context.profile_lock:
            return_to = self.server.app_context.profile_redirect_return_to
            if return_to == path:
                self.server.app_context.profile_redirect_return_to = None
                self._profile_return_without_refresh = True
        if getattr(self, "_language_return", None) is not None:
            validate_language_page_v1(
                self.server.app_context, self._language_return[0], check_files=True)
        return True

    def _open_managed_item(self, family: str, values: dict[str, str]) -> None:
        self._exact_fields(values, {"handle", "generation"})
        generation = self._form_integer(values, "generation", minimum=1)
        with self.server.app_context.lock:
            entry = self.server.app_context.managed_stateful.resolve(
                family,
                handle=values["handle"],
                generation=generation,
            )
            root = self.server.app_context.managed_stateful.root(family)
        if family == "sessions":
            self._activate_session(open_guided_session_v1(root, entry))
            location = "/sessions/current"
        elif family == "matches":
            self._activate_match(open_unified_match_v1(root, entry))
            location = "/matches/current"
        else:
            self._activate_learning(open_unified_learning_corpus_v1(root, entry))
            location = "/learning/current"
        self._refresh_category(family)
        self._redirect(location)

    def _take_creation_notice(self, family: str) -> str:
        with self.server.app_context.lock:
            message_key = self.server.app_context.stateful_creation_notices.pop(family, None)
        if message_key is None:
            return ""
        locale = self._frontend_state().locale
        notice = translate_frontend_message_v1(locale, message_key)
        return (
            f'<aside class="profile-warning" role="status" lang="{locale}">'
            f"{escape(notice)}</aside>"
        )

    def _profile_creation_snapshot(
        self,
        values: dict[str, str],
        fields: tuple[str, ...],
    ):
        if set(values) - set(fields):
            from .player_seat_setup import SeatSetupError
            raise SeatSetupError("outdated_form")
        for name in fields:
            if name != "profile_generation":
                values.setdefault(name, "")
        self._exact_fields(values, set(fields))
        generation = self._form_integer(values, "profile_generation", minimum=0)
        del values["profile_generation"]
        with self.server.app_context.lock:
            state = self.server.app_context.frontend_profile
            if state.generation != generation:
                raise StaleFrontendProfileGenerationError
            if state.load_status == "invalid":
                raise InvalidFrontendProfileResetRequiredError
            return state.document, generation

    def _save_creation_profile(self, prepared, *, family: str) -> bool:
        if prepared.profile_document is None:
            with self.server.app_context.lock:
                self.server.app_context.stateful_creation_notices[family] = (
                    "creation.profile_capacity_warning"
                )
            return False
        try:
            save_prepared_frontend_profile_v1(
                self.server.app_context,
                requested=prepared.profile_document,
                expected_generation=prepared.expected_profile_generation,
            )
        except (
            StaleFrontendProfileGenerationError,
            FrontendProfilePersistenceConflictError,
        ):
            with self.server.app_context.lock:
                self.server.app_context.stateful_creation_notices[family] = (
                    "creation.profile_save_warning"
                )
        except FrontendProfilePersistenceSizeError:
            with self.server.app_context.lock:
                self.server.app_context.stateful_creation_notices[family] = (
                    "creation.profile_capacity_warning"
                )
        except OSError:
            with self.server.app_context.lock:
                self.server.app_context.stateful_creation_notices[family] = (
                    "creation.profile_storage_warning"
                )
        else:
            with self.server.app_context.lock:
                self.server.app_context.stateful_creation_notices.pop(family, None)
            return True
        return False

    def _publish_creation_feedback(self, active, family, profile_saved):
        if not profile_saved:
            return
        with feedback_lock(active):
            with self.server.app_context.lock:
                current = getattr(self.server.app_context.managed_stateful, "active_" + family)
                if current is not active:
                    return
            attempt = active.operation_feedback.begin()
            active.operation_feedback.publish(attempt, feedback_source(active),
                                               (family + "_created", ()))

    def _create_session(self, values: dict[str, str]) -> None:
        profile, generation = self._profile_creation_snapshot(
            values,
            PROFILE_DRIVEN_SESSION_CREATE_FIELDS,
        )
        if not self._submit_seat_setup("sessions", profile, values, generation):
            self._redirect("/sessions")
            return
        discovery = self._refresh_category("sessions")
        prepared = prepare_profile_driven_session_creation_v1(
            values,
            profile=profile,
            expected_profile_generation=generation,
            existing_session_ids=tuple(
                item.semantic_product_id
                for item in discovery.view.items
                if item.semantic_product_id is not None
            ),
            entropy_source=secrets.token_bytes,
        )
        session_id = prepared.session_id
        storage_name = build_managed_item_storage_name_v1(
            family="sessions",
            product_id=session_id,
        )
        with self.server.app_context.lock:
            root = self.server.app_context.managed_stateful.root("sessions")
        active = create_guided_session_v1(
            root,
            handle=build_managed_item_handle_v1(
                family="sessions",
                basename=storage_name,
            ),
            session_id=session_id,
            players=prepared.players,
            capture_mode=prepared.capture_mode,
            local_player_id=prepared.local_player_id,
        )
        profile_saved = self._save_creation_profile(prepared, family="sessions")
        self._activate_session(active)
        self._publish_creation_feedback(active, "session", profile_saved)
        self._refresh_category("sessions")
        self._redirect("/sessions/current")

    def _submit_seat_setup(self, family, profile, values, generation, *, local_timestamp=None):
        try:
            return submit_seat_setup_v1(self.server.app_context, family, profile, values,
                                        generation=generation, local_timestamp=local_timestamp)
        except ValueError:
            self._current_safe_values = capture_safe_submitted_values_v1(
                self._current_form_definition, values)
            raise

    def _import_session(self, body: bytes, content_type: str) -> None:
        upload = parse_managed_item_json_upload_v1(
            body,
            content_type=content_type,
            expected_file_field="session_file",
        )
        session_id = get_guided_session_import_product_id_v1(upload.document)
        storage_name = build_managed_item_storage_name_v1(
            family="sessions",
            product_id=session_id,
        )
        with self.server.app_context.lock:
            root = self.server.app_context.managed_stateful.root("sessions")
        active = import_guided_session_v1(
            root,
            handle=build_managed_item_handle_v1(
                family="sessions",
                basename=storage_name,
            ),
            document=dict(upload.document),
        )
        self._activate_session(active)
        self._refresh_category("sessions")
        self._redirect("/sessions/current")

    def _session_operation(self, path: str, values: dict[str, str]) -> None:
        try:
            active = self._bound_active("sessions", values)
        except KeyError as error:
            if path in {"/sessions/review-decision", "/sessions/review-whole-game"}:
                raise RecordedDecisionReviewConflictError("context_changed") from error
            raise
        expected_revision = self._form_integer(
            values,
            "expected_revision",
            minimum=0,
        )
        with active.lock:
            if active.state.revision != expected_revision:
                raise StaleFrontendWorkflowRevisionError
        values = dict(values)
        del values["expected_revision"]
        if path == "/sessions/review-whole-game":
            from .forced_card_guidance import session_guidance
            if session_guidance(self, active, values):
                return
            try:
                selection = parse_recorded_review_selection_v1({
                    "decision_selection": values.get("decision_selection", "")})
            except ValueError as error:
                raise RecordedRolloutFormError("invalid_selection") from error
            destination = (session_batch_routes.DECISIONS + "/" + selection if active.review_page
                           else "/sessions/current")
            self._rollout_execution_started = True
            notice = execute_recorded_session_decision_v1(
                self.server.app_context, active, selection=selection, rollout_form=values,
            )
            if notice is None:
                self._redirect(destination + "#session-rollout-result")
            else:
                self._retain_form_feedback(
                    self._current_form_definition,
                    issues=(recorded_rollout_notice_feedback_v1(notice),),
                    status=HTTPStatus.BAD_REQUEST)
                self._session_page(status=HTTPStatus.BAD_REQUEST)
            return
        if path == "/sessions/review-decision":
            selection = parse_recorded_review_selection_v1(values)
            destination = (session_batch_routes.DECISIONS + "/" + selection if active.review_page
                           else "/sessions/current")
            execute_recorded_session_decision_v1(
                self.server.app_context, active, selection=selection,
            )
            self._redirect(destination + "#session-result")
            return
        if path == "/sessions/analyze":
            export_options = build_session_position_options_from_form_v1(values)
            from .forced_card_guidance import session_guidance
            if session_guidance(self, active, values, export_options=export_options):
                return
            operation = execute_guided_session_position_v1(
                active,
                export_options=export_options,
                execution_options=default_guided_session_execution_options_v1(),
                frontend_form_values=values,
            )
        else:
            execution_options = build_session_historical_execution_options_from_form_v1(values)
            operation = execute_guided_session_historical_v1(
                active,
                execution_options=execution_options,
                frontend_form_values=values,
            )
        if not self._session_operation_rejected(operation):
            self._redirect("/sessions/current")

    def _session_operation_rejected(self, operation):
        if operation.status in {"rejected", "unavailable", "conflict", "stale"}:
            status = (
                HTTPStatus.CONFLICT
                if operation.status in {"conflict", "stale"}
                else HTTPStatus.BAD_REQUEST
            )
            definition = self._current_form_definition
            self._retain_form_feedback(
                definition,
                issues=map_frontend_exception_v1(
                    ValueError(operation.message),
                    definition,
                    status=status,
                ),
                status=status,
            )
            self._session_page(status=status)
            return True
        return False

    def _session_input(self, path, body, content_type):
        """Order the native submission and its feedback, then release *all* locks."""
        app = self.server.app_context
        with app.managed_stateful.session_lifecycle_lock:
            with app.lock:
                active = self._submitted_active = app.managed_stateful.active_session
            if active is None:
                raise StaleFrontendWorkflowRevisionError()
            with active.lock:
                try:
                    before = active.generation
                    was_ready = active.state.validation.position_export.status == "available"
                    active.require_attached()
                    values = self._flat_form(body, content_type, repeated_cards=True)
                    if "hand_view" in values:
                        if path != "/sessions/command" or app.recording_task == "/record-after":
                            raise DeclarationConflict()
                        strip_hand_controls(active, values, session=True)
                    progress = values.pop("pickup_progress", None) == "show"
                    draft = values.pop("_bid_draft", None) if path in LIVE_ROUTES else None
                    if draft is not None:
                        check_bid_draft(active, draft, session=True)
                    if path == "/sessions/command" and "observation_form" in values:
                        from .completion_recording import save_observation
                        from .primary_tasks import session_live_play
                        location = save_observation(active, values, session=True,
                            live_page=session_live_play(app, active.state))
                    elif path == "/sessions/command" and "pickup_form" in values:
                        location = save_pickup(active, values, session=True,
                                               live_page=app.recording_task != "/record-after")
                    elif path == "/sessions/command" and "bidding_form" in values:
                        location = save_bidding(active, values, session=True,
                            live_page=(app.recording_task == "/live-play" or
                                app.recording_task != "/record-after"
                                and active.state.capture_mode == "live"))
                    elif path in CARD_ENTRY_ROUTES:
                        location = dispatch_card_entry(app, path, values)
                    elif path == "/sessions/command" and (
                            "declaration_form" in values or "declaration_selection" in values):
                        location = dispatch_compact_declaration(app, path, values)
                    elif path == "/sessions/command" and (
                            "time_form" in values or "time_selection" in values):
                        location = dispatch_local_metadata(app, path, values)
                    else:
                        if any(type(value) is not str for value in values.values()):
                            raise ValueError("Form fields must contain text.")
                        location = self._apply_session_input(active, path, values)
                        if location is None:
                            return
                    attempt = None
                    if path in LIVE_ROUTES:
                        attempt = reserve_live_attempt(app, active)
                    elif "observation_form" not in values and (
                            values.get("kind") != "set_game_metadata" or not was_ready
                            and active.state.phase == "play"):
                        attempt = after_live_edit(app, active, before)
                    if attempt is not None:
                        location = ("/sessions/current#auction-help" if attempt.auction else
                                    "/sessions/current#prepare-game" if attempt.pickup is not None
                                     else "/sessions/current#session-recording")
                    if path == "/sessions/play":
                        from .card_entry_http import card_landing, card_redirect_guard
                        from .primary_tasks import session_live_play
                        if session_live_play(app, active.state):
                            anchor = card_landing(active, session=True)
                            location = "/sessions/current#" + anchor
                            self._retained_delivery_guard = card_redirect_guard(
                                app, active, anchor, session=True)
                    location = bid_draft_location(location, draft)
                    self._clear_redirect_feedback()
                except (ValueError, StaleFrontendWorkflowRevisionError) as error:
                    stale = isinstance(error, StaleFrontendWorkflowRevisionError)
                    key = getattr(self._current_form_definition, "form_key", "")
                    if stale and (path in LIVE_ROUTES or key.startswith("session.prepare.")
                                  or active.live.effort is not None
                                  and getattr(error, "reason", "stale") == "stale"):
                        # A superseded form owns its response, not this source's feedback.
                        self._send_common_error(HTTPStatus.CONFLICT)
                    elif not self._reject_registered_form(error, status=(
                            HTTPStatus.CONFLICT if stale else HTTPStatus.BAD_REQUEST)):
                        raise
                    return
        if attempt is not None and (attempt.auction or progress and attempt.pickup):
            from threading import Thread
            Thread(target=run_live_attempt, args=(app, active, attempt), daemon=True).start()
            self._redirect(location, clear_feedback=False)
        else:
            self._finish_session_input(active, attempt, location)

    def _apply_session_input(self, active, path, values):
        self._bound_active("sessions", values)
        revision = self._form_integer(values, "expected_revision", minimum=0)
        del values["expected_revision"]
        if active.state.revision != revision:
            raise StaleFrontendWorkflowRevisionError()
        if path in LIVE_ROUTES:
            if self.server.app_context.recording_task == "/record-after":
                raise StaleFrontendWorkflowRevisionError()
            configure_live(active, path, values,
                           profile=self.server.app_context.frontend_profile.document)
            return "/sessions/current#session-recording"
        binding = values.pop("input_binding", None)
        if binding is not None and (not binding.isascii()
                or not hmac.compare_digest(binding, control_binding(active, path))):
            raise StaleFrontendWorkflowRevisionError()
        if path == "/sessions/undo":
            self._exact_fields(values, {"target_revision"})
            operation = rewind_guided_session_v1(active, target_revision=(
                self._form_integer(values, "target_revision", minimum=0)))
        else:
            edit = build_session_edit_from_form_v1(values, current_revision=revision)
            operation = apply_guided_session_edit_v1(active, edit)
        return None if self._session_operation_rejected(operation) else "/sessions/current"

    def _finish_session_input(self, active, attempt, location):
        if attempt is not None:
            run_live_attempt(self.server.app_context, active, attempt)
        # A slow completion must not clear feedback from a newer input or owner.
        self._redirect(location, clear_feedback=False)

    def _create_match(self, values: dict[str, str | list[str]]) -> None:
        if any(type(value) is not str for value in values.values()):
            raise ValueError("Match creation fields must contain text.")
        text_values = {name: str(value) for name, value in values.items()}
        from .profile_driven_creation import PROFILE_DRIVEN_LOCAL_MATCH_CREATE_FIELDS
        local = "time_form" in text_values
        timestamp = (prepare_match_creation_time(self.server.app_context, text_values)
                     if local and text_values.get("setup_action") not in MATCH_PERSON_SETUP_ACTIONS
                     else None)
        profile, generation = self._profile_creation_snapshot(
            text_values,
            (PROFILE_DRIVEN_LOCAL_MATCH_CREATE_FIELDS
             if local else PROFILE_DRIVEN_MATCH_CREATE_FIELDS),
        )
        if not self._submit_seat_setup("matches", profile, text_values, generation,
                                       local_timestamp=timestamp):
            setup = current_seat_setup_v1(self.server.app_context, "matches", profile)
            self._redirect("/matches/new" + ("#match-setup-review" if setup.reviewed else ""))
            return
        if local:
            text_values = canonical_time_payload(text_values, timestamp)
        discovery = self._refresh_category("matches")
        prepared = prepare_profile_driven_match_creation_v1(
            text_values,
            profile=profile,
            expected_profile_generation=generation,
            existing_match_ids=tuple(
                item.semantic_product_id
                for item in discovery.view.items
                if item.semantic_product_id is not None
            ),
            entropy_source=secrets.token_bytes,
        )
        match_id = prepared.match_id
        storage_name = build_managed_item_storage_name_v1(
            family="matches",
            product_id=match_id,
        )
        with self.server.app_context.lock:
            root = self.server.app_context.managed_stateful.root("matches")
        active = create_unified_match_v1(
            root,
            handle=build_managed_item_handle_v1(
                family="matches",
                basename=storage_name,
            ),
            values=prepared.product_values,
        )
        profile_saved = self._save_creation_profile(prepared, family="matches")
        self._activate_match(active)
        self._publish_creation_feedback(active, "match", profile_saved)
        self._refresh_category("matches")
        self._redirect("/matches/position/1#match-recording")

    def _import_match(self, body: bytes, content_type: str) -> None:
        upload = parse_managed_item_json_upload_v1(
            body,
            content_type=content_type,
            expected_file_field="workspace_file",
        )
        resumed = resume_match_workspace_document_v1(upload.document).document
        match_id = resumed.workspace.match_definition.match_id
        storage_name = build_managed_item_storage_name_v1(
            family="matches",
            product_id=match_id,
        )
        with self.server.app_context.lock:
            root = self.server.app_context.managed_stateful.root("matches")
        active = import_unified_match_v1(
            root,
            handle=build_managed_item_handle_v1(
                family="matches",
                basename=storage_name,
            ),
            document=upload.document,
        )
        self._activate_match(active)
        self._refresh_category("matches")
        self._redirect("/matches/current")

    def _match_analysis_admitted(self, attempt):
        # Both producers call this under the lock that installed this exact attempt.
        self._match_analysis_owner = replace(self._match_analysis_owner, attempt=attempt)

    def _redirect_match_report(self, report_id):
        owner = self._match_analysis_owner
        if owner is None:
            self._redirect(f"/matches/reports/{report_id}")
            return
        app = self.server.app_context
        with owner.active.capture.lock, app.lock:
            current = owner.current(app)
            if current:
                self._clear_redirect_feedback()
        if current:
            self._redirect(f"/matches/reports/{report_id}", clear_feedback=False)
        else:
            self._send_common_error(HTTPStatus.CONFLICT)

    def _match_operation(
        self,
        path: str,
        values: dict[str, str | list[str]],
    ) -> None:
        try:
            active = self._bound_active("matches", values)
        except KeyError as error:
            raise RecordingOpenConflict() from error
        if path.endswith("/reload"):
            if set(values) - {"match_position"}:
                raise ValueError("Reload accepts only match_position.")
            position = int(values.get("match_position", "1"))
            with active.capture.lock:
                select_unified_match_position_v1(active, position)
                result = reload_unified_match_v1(active)
        elif path.endswith("/analysis"):
            decision_binding = None
            observer = None
            if values.get("operation") == "analyze_decision":
                from .forced_card_guidance import match_guidance
                if match_guidance(self, active, values):
                    return
                with active.capture.lock:
                    require_bound_match_decision(active, values)
                    decision_binding = dict(values)
                    self._match_analysis_owner = MatchAnalysisOwner.capture(active)
                    observer = self._match_analysis_admitted
                    values.pop("visible_decision_index")
                    values.pop("decision_selection")
            if "review_binding" in values:
                self._match_review_return = True
                with self.server.app_context.managed_stateful.match_lifecycle_lock:
                    with active.capture.lock:
                        with self.server.app_context.lock:
                            if self.server.app_context.managed_stateful.active_match is not active:
                                raise RecordingOpenConflict()
                        require_match_review_binding_v1(active, values)
                    result = execute_unified_match_analysis_v1(
                        active, values, decision_binding=decision_binding,
                        app_context=self.server.app_context, admission_observer=observer)
                    with active.capture.lock:
                        try:
                            require_recording_fresh_v1(active, "matches")
                        except RecordingOpenConflict:
                            active.capture.report_store.clear()
                            raise
            else:
                result = execute_unified_match_analysis_v1(
                    active, values, decision_binding=decision_binding,
                    app_context=self.server.app_context, admission_observer=observer)
        elif path == MATCH_DECISION_SELECTION_ROUTE:
            supplied_return = values.get("return_to", "")
            self._match_review_return = (
                isinstance(supplied_return, str) and supplied_return.startswith(
                    ("/matches/review/", "/matches/reports/")))
            report_return = (_MATCH_REPORT_PATTERN.fullmatch(supplied_return)
                             if isinstance(supplied_return, str) else None)
            if report_return is not None:
                with active.capture.lock:
                    status, report = get_unified_match_report_v1(active, report_return.group(1))
                    if (status == "found" and report is not None
                            and report.match_position == active.selected_position):
                        self._current_match_report_id = report.report_id
            return_to = select_match_decision(active, values)
            with self.server.app_context.lock:
                self.server.app_context.form_feedback.clear("matches")
            if self.headers.get("X-SkatMind-Selection") == "prepare":
                report = _MATCH_REPORT_PATTERN.fullmatch(return_to)
                self._match_page(active, position=active.selected_position,
                    report_id=None if report is None else report.group(1),
                    review=return_to.startswith(("/matches/review/", "/matches/reports/")))
            else:
                self._redirect(return_to + "#match-decision-controls")
            return
        elif path == "/matches/review-whole-game":
            self._match_review_return = True
            from .forced_card_guidance import match_guidance
            if match_guidance(self, active, values):
                return
            self._rollout_execution_started = True
            with active.capture.lock:
                require_bound_match_decision(active, values)
                self._match_analysis_owner = MatchAnalysisOwner.capture(active)

            report, retained = execute_unified_match_rollout(
                active, values, app_context=self.server.app_context,
                admission_observer=self._match_analysis_admitted)
            if report.value.status != "executed":
                raise ValueError("Selected Match decision is unavailable.")
            rollout = report.value.result.document["whole_game_rollout_result"]
            if rollout["status"] != "complete":
                issues = (FrontendValidationIssueV1(field_key=None,
                    message_key="validation.rollout.incomplete_attempt"),)
                if self._publish_form_rejection(
                        self._current_form_definition, issues, HTTPStatus.BAD_REQUEST):
                    self._match_page(active, position=report.match_position,
                        report_id=retained.report_id, review=True, status=HTTPStatus.BAD_REQUEST)
            else:
                self._redirect_match_report(report.report_id)
            return
        else:
            raise RuntimeError("Unexpected Match operation route.")
        selected = result.state.get("selected_position", active.selected_position)
        position = selected if type(selected) is int and 1 <= selected <= 36 else 1
        if result.http_status == HTTPStatus.OK:
            if path.endswith("/analysis"):
                report_id = result.state.get("selected_report_id")
                if type(report_id) is not str:
                    raise SkatMindInvariantError("Applied analysis did not retain a Report.")
                self._redirect_match_report(report_id)
            else:
                self._redirect(f"/matches/position/{position}#match-recording")
            return
        self._reject_match_result(active, position, result)

    def _reject_match_result(self, active, position, result):
        definition = self._current_form_definition
        issues = map_frontend_exception_v1(
            ValueError(result.message), definition, status=result.http_status)
        if not self._publish_form_rejection(definition, issues, result.http_status):
            return
        self._match_page(
            active,
            position=position,
            review=getattr(self, "_match_review_return", False),
            status=result.http_status,
        )

    def _transfer_match(self, path: str, values: dict[str, str]) -> None:
        source_handle = values.pop("managed_handle", None)
        target_handle = values.pop("target_managed_handle", None)
        with self.server.app_context.lock:
            source = self.server.app_context.managed_stateful.active_match
            target = self.server.app_context.managed_stateful.active_learning
            if source is None or target is None:
                raise ValueError("Open both a managed Match and Learning Corpus first.")
            if source_handle != source.handle or target_handle != target.handle:
                raise StaleFrontendWorkflowRevisionError
        if path.endswith("transfer-workspace"):
            self._exact_fields(
                values,
                {
                    "selection_mode",
                    "same_revision_resolution",
                    "expected_catalog_revision",
                },
            )
            result = transfer_active_match_workspace_to_corpus_v1(
                source,
                target,
                selection_mode=values["selection_mode"],
                same_revision_resolution=values["same_revision_resolution"],
                expected_catalog_revision=self._form_integer(
                    values,
                    "expected_catalog_revision",
                    minimum=0,
                ),
            )
            report_id = None
        else:
            self._exact_fields(values, {"report_id", "match_snapshot_id"})
            result = transfer_active_match_report_to_corpus_v1(
                source,
                target,
                report_id=values["report_id"],
                match_snapshot_id=values["match_snapshot_id"],
            )
            report_id = values["report_id"]
        target_result = target.last_result
        status = HTTPStatus.OK if target_result is None else target_result.http_status
        with source.capture.lock:
            retired = source.retired
        if retired:
            # An independently captured transfer keeps its own outcome and target.
            self._redirect("/learning/current")
            return
        if status == HTTPStatus.OK:
            with source.capture.lock:
                source.transfer_notice = result.message
                source.transfer_feedback_key = {
                    "applied": ("feedback.transfer_report" if report_id is not None
                                else "feedback.transfer_version"),
                    "unchanged": "feedback.transfer_unchanged",
                    "resolution_required": "feedback.transfer_resolution",
                }.get(result.status)
                if (result.status == "applied" and report_id is None
                        and target_result is not None
                        and target_result.state.get("relation") == "duplicate_snapshot"):
                    source.transfer_feedback_key = "feedback.version_selected"
            location = (
                f"/matches/position/{source.selected_position}"
                if report_id is None
                else f"/matches/reports/{report_id}"
            )
            self._redirect(location)
            return
        definition = self._current_form_definition
        self._retain_form_feedback(
            definition,
            issues=map_frontend_exception_v1(
                ValueError(result.message),
                definition,
                status=status,
            ),
            status=status,
        )
        self._match_page(
            source,
            position=source.selected_position,
            report_id=report_id,
            status=status,
        )

    def _create_learning(self, values: dict[str, str]) -> None:
        profile, generation = self._profile_creation_snapshot(
            values,
            PROFILE_DRIVEN_LEARNING_CREATE_FIELDS,
        )
        discovery = self._refresh_category("corpora")
        prepared = prepare_profile_driven_learning_creation_v1(
            values,
            profile=profile,
            expected_profile_generation=generation,
            existing_corpus_ids=tuple(
                item.semantic_product_id
                for item in discovery.view.items
                if item.semantic_product_id is not None
            ),
            entropy_source=secrets.token_bytes,
        )
        corpus_id = prepared.corpus_id
        storage_name = build_managed_item_storage_name_v1(
            family="corpora",
            product_id=corpus_id,
        )
        with self.server.app_context.lock:
            root = self.server.app_context.managed_stateful.root("corpora")
        active = create_unified_learning_corpus_v1(
            root,
            handle=build_managed_item_handle_v1(
                family="corpora",
                basename=storage_name,
            ),
            corpus_id=corpus_id,
        )
        profile_saved = self._save_creation_profile(prepared, family="corpora")
        self._activate_learning(active)
        self._publish_creation_feedback(active, "learning", profile_saved)
        self._refresh_category("corpora")
        self._redirect("/learning/current")

    def _learning_operation(
        self,
        body: bytes,
        content_type: str,
    ) -> None:
        preparation_result = None
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type == "multipart/form-data":
            upload = parse_learning_corpus_multipart_upload_v1(
                body,
                content_type=content_type,
            )
            fields = dict(upload.fields)
            active = self._bound_active("corpora", fields)
            operation = fields.get("operation")
            if operation == "import_match_workspace":
                expected = {
                    "operation",
                    "selection_mode",
                    "same_revision_resolution",
                    "expected_catalog_revision",
                }
                if set(fields) != expected or upload.file_field != "workspace_file":
                    raise ValueError("Workspace import fields are incomplete or unsupported.")
                import_workspace_bytes_into_unified_learning_v1(
                    active,
                    upload.file_content,
                    selection_mode=fields["selection_mode"],
                    same_revision_resolution=fields["same_revision_resolution"],
                    expected_catalog_revision=int(fields["expected_catalog_revision"]),
                )
            elif operation == "import_strategy_teacher_report":
                expected = {"operation", "match_snapshot_id"}
                if set(fields) != expected or upload.file_field != "report_source_file":
                    raise ValueError("Report-source import fields are incomplete or unsupported.")
                import_report_source_bytes_into_unified_learning_v1(
                    active,
                    upload.file_content,
                    match_snapshot_id=fields["match_snapshot_id"],
                )
            else:
                raise ValueError("Multipart operation is not supported.")
        else:
            values = self._text_form(body, content_type)
            active = self._bound_active("corpora", values)
            operation = values.get("operation")
            if operation == "reload_corpus":
                self._exact_fields(values, {"operation"})
                reload_unified_learning_corpus_v1(active)
            elif operation == "select_current_snapshot":
                self._exact_fields(
                    values,
                    {
                        "operation",
                        "match_id",
                        "match_snapshot_id",
                        "expected_catalog_revision",
                    },
                )
                select_unified_learning_current_snapshot_v1(
                    active,
                    match_id=values["match_id"],
                    match_snapshot_id=values["match_snapshot_id"],
                    expected_catalog_revision=self._form_integer(
                        values,
                        "expected_catalog_revision",
                        minimum=0,
                    ),
                )
            elif operation == "remove_strategy_teacher_report":
                self._exact_fields(values, {"operation", "source_binding_id"})
                remove_unified_learning_report_source_v1(
                    active,
                    source_binding_id=values["source_binding_id"],
                )
            elif operation == "clear_strategy_teacher_reports":
                self._exact_fields(values, {"operation"})
                clear_unified_learning_report_sources_v1(active)
            elif operation == "prepare_learning_artifacts":
                self._exact_fields(
                    values,
                    {
                        "operation",
                        "dataset_id",
                        "known_player_seed",
                        "unseen_player_seed",
                        "train_weight",
                        "validation_weight",
                        "test_weight",
                    },
                )
                preparation_result = prepare_unified_learning_artifacts_v1(
                    active,
                    dataset_id=values["dataset_id"],
                    known_player_seed=self._form_integer(values, "known_player_seed"),
                    unseen_player_seed=self._form_integer(values, "unseen_player_seed"),
                    train_weight=self._form_integer(values, "train_weight", minimum=1),
                    validation_weight=self._form_integer(
                        values,
                        "validation_weight",
                        minimum=1,
                    ),
                    test_weight=self._form_integer(values, "test_weight", minimum=1),
                )
            else:
                raise ValueError("Learning operation is not supported.")
        result = preparation_result if preparation_result is not None else active.last_result
        status = HTTPStatus.OK if result is None else result.http_status
        if status == HTTPStatus.OK:
            location = "/learning/current"
            if preparation_result is not None and preparation_result.status == "prepared":
                with active.corpus.lock:
                    if active.last_result is not preparation_result:
                        raise LanguageContextConflict
                    try:
                        location = prepared_result_location(self.server.app_context, active)
                    except DebriefUnavailable as error:
                        raise LanguageContextConflict from error
            self._redirect(location)
            return
        definition = self._current_form_definition
        self._retain_form_feedback(
            definition,
            issues=map_frontend_exception_v1(
                ValueError("The Learning operation could not be applied."),
                definition,
                status=status,
            ),
            status=status,
        )
        self._learning_page(status=status)

    def _stateful_post(
        self,
        path: str,
        body: bytes,
        content_type: str,
    ) -> None:
        if path in ("/sessions/command", MATCH_RECORDING_INPUT_ROUTE, "/matches/api/v1/operation"):
            parsed = self._urlencoded_form(body, content_type)
            if (path != MATCH_RECORDING_INPUT_ROUTE and "pickup_action" in parsed
                    and parsed["pickup_action"] != ["save"]):
                from .live_pickup_draft import handle_pickup_navigation
                try:
                    handle_pickup_navigation(self, path, self._flat_form(
                        body, content_type, repeated_cards=True))
                except DeclarationConflict:
                    self._send_common_error(HTTPStatus.CONFLICT)
                return
            if path != "/matches/api/v1/operation" and "hand_action" in parsed:
                try:
                    handle_hand_navigation(self, path, parsed)
                except DeclarationConflict:
                    self._send_common_error(HTTPStatus.CONFLICT)
                return
        if path in pickup_review.ROUTES:
            try:
                pickup_review.submit(self, path, self._text_form(body, content_type))
            except RecordingOpenConflict:
                self._send_common_error(409)
            return
        if path in CENT_ROUTES:
            from .cent_entry import dispatch_entry
            self._redirect(dispatch_entry(self.server.app_context, path,
                self._text_form(body, content_type), activate_session=self._activate_session))
            return
        if path in ACCOUNTING_ROUTES:
            self._redirect(dispatch_accounting(self.server.app_context, path,
                self._text_form(body, content_type), activate_session=self._activate_session))
            return
        if path in EVENT_ROUTES:
            self._redirect(dispatch_event_context(self.server.app_context, path,
                self._text_form(body, content_type), locale=self._frontend_state().locale))
            return
        if path in HISTORICAL_POST_ROUTES:
            from .saved_historical_reviews import handle_post
            handle_post(self, path, self._text_form(body, content_type))
            return
        if path in AUTOMATIC_POST_ROUTES:
            from .automatic_learning_http import handle_post
            handle_post(self, path, self._text_form(body, content_type))
            return
        if path in (*MATCH_LIVE_ROUTES, MATCH_RECORDING_INPUT_ROUTE, "/matches/cards",
                    "/matches/api/v1/operation", "/matches/recovery/apply"):
            handle_match_input(self, path, body, content_type)
            return
        if path == LEARNING_ADD_ROUTE:
            dispatch_learning_direct_entry(self, self._text_form(body, content_type))
            return
        if path in DEBRIEF_POST_ROUTES:
            handle_debrief_post(self, path, self._text_form(body, content_type))
            return
        if path in DELETION_POST_ROUTES:
            dispatch_recording_deletion(self, path, self._text_form(body, content_type))
            return
        if path in (*LIVE_ROUTES, "/sessions/cards", "/sessions/play",
                    "/sessions/command", "/sessions/undo"):
            self._session_input(path, body, content_type)
            return
        if path == "/sessions/import":
            self._import_session(body, content_type)
            return
        if path == "/matches/import":
            self._import_match(body, content_type)
            return
        if path == "/learning/api/v1/operations":
            self._learning_operation(body, content_type)
            return
        if path in {
            "/matches/api/v1/reload",
            "/matches/api/v1/analysis",
            "/matches/review-whole-game",
            MATCH_DECISION_SELECTION_ROUTE,
        }:
            self._match_operation(
                path,
                self._flat_form(body, content_type, repeated_cards=True),
            )
            return
        values = self._text_form(body, content_type)
        if path == RETRY_MATCH_ROUTE:
            handle_retry_saving(self, values)
        elif path in WHOLE_MATCH_ACTIONS:
            from .whole_match_web import dispatch
            dispatch(self, path, values)
        elif path in session_batch_routes.ACTIONS:
            from .session_batch_web import submit
            submit(self, path, values)
        elif path == "/learning/analysis-selection":
            from .saved_match_analyses import change_selection
            change_selection(self, values)
        elif path == "/sessions/retry-saving":
            from .session_evidence_retention import save_pending_session
            active = self._bound_active("sessions", values)
            self._exact_fields(values, {"save_token"})
            save_pending_session(self.server.app_context, active, values["save_token"])
            self._session_page()
        elif path == OPEN_RECORDING_ROUTE:
            self._redirect(open_recording_for_review_v1(self.server.app_context, values))
        elif path in RECOVERY_ROUTES:
            try:
                active = self._bound_active("matches", values)
            except KeyError as error:
                raise MatchRecoveryConflict() from error
            self._redirect(dispatch_match_recovery(self.server.app_context, active, path, values))
        elif path == "/sessions/create":
            self._create_session(values)
        elif path == "/sessions/open":
            self._open_managed_item("sessions", values)
        elif path == "/sessions/reload":
            active = self._bound_active("sessions", values)
            if values:
                raise ValueError("Session reload accepts only its managed handle.")
            reload_guided_session_v1(active)
            self._redirect("/sessions/current")
        elif path.startswith("/sessions/"):
            self._session_operation(path, values)
        elif path == "/matches/open":
            self._open_managed_item("matches", values)
        elif path == "/matches/api/v1/create":
            self._create_match(values)
        elif path.startswith("/matches/transfer-"):
            self._transfer_match(path, values)
        elif path == "/learning/create":
            self._create_learning(values)
        elif path == "/learning/open":
            self._open_managed_item("corpora", values)
        else:
            raise RuntimeError("Stateful POST route dispatch is incomplete.")

    @manual_delivery_operation
    def do_GET(self) -> None:
        self._match_analysis_owner = None
        self._native_editor_return = None
        self._bid_draft = None
        self._declaration_return_token = None
        self._declaration_draft_return = None
        self._native_declaration_values = None
        self._native_draft_deadline = None
        self._native_draft_authorization = None
        self._request_frontend = None
        self._operation_feedback_delivery = None
        self._visible_operation_feedback = None
        self._rendered_language_source = None
        self._language_return = None
        self._language_return_token = None
        self._language_only_return = False
        self._language_profile_saved = False
        try:
            try:
                parsed = urlsplit(self.path)
            except ValueError:
                self._send_common_error(HTTPStatus.BAD_REQUEST)
                return
            if not self._authorize_get(parsed.path, parsed.query):
                return
            if parsed.path in _ASSETS:
                package, resource_name, content_type = _ASSETS[parsed.path]
                content = files(package).joinpath(resource_name).read_bytes()
                self._send_bytes(HTTPStatus.OK, content, content_type=content_type)
                return
            if parsed.path in _STATEFUL_POST_ROUTES:
                self._send_common_error(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    extra_headers=(("Allow", "POST"),),
                )
                return
            if parsed.path in FRONTEND_PROFILE_ACTION_ROUTES:
                self._send_common_error(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    extra_headers=(("Allow", "POST"),),
                )
                return
            if not self._consume_profile_redirect_return(parsed.path):
                return
            if self._stateful_get(parsed.path):
                return
            if "/assets/" in parsed.path:
                self._error_page(HTTPStatus.NOT_FOUND, "Page not found", "Not found.")
                return
            if parsed.path in GUIDED_DOWNLOAD_ROUTE_PATHS:
                self._download(parsed.path)
                return
            if parsed.path in GUIDED_ACTION_ROUTE_PATHS:
                self._send_common_error(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    extra_headers=(("Allow", "POST"),),
                )
                return
            if parsed.path not in APP_ROUTE_PATHS:
                self._error_page(HTTPStatus.NOT_FOUND, "Page not found", "Not found.")
                return
            self._page(parsed.path)
        except DeclarationConflict:
            self._rendered_language_source = None
            self._send_common_error(HTTPStatus.CONFLICT)
        except DeclarationDraftConflict:
            self._declaration_draft_conflict_page(parsed.path)
        except LanguageContextConflict:
            self._language_conflict_page(parsed.path)
        except KeyError:
            self._error_page(HTTPStatus.NOT_FOUND, "Artifact unavailable", "Not found.")
        except LearningCorpusPreparedDownloadUnavailableError as error:
            status = HTTPStatus.NOT_FOUND if error.reason == "missing" else HTTPStatus.CONFLICT
            self._error_page(status, "Artifact unavailable", "Prepared sources changed.")
        except RecordedDecisionReviewConflictError as error:
            self._retain_form_feedback(
                get_frontend_form_by_key_v1("session.review_decision"),
                issues=(recorded_review_feedback_v1(error, status=HTTPStatus.CONFLICT),),
                status=HTTPStatus.CONFLICT,
            )
            self._session_page(status=HTTPStatus.CONFLICT)
        except RecordingOpenConflict:
            active = self._active_match()
            self._retain_form_feedback(
                get_frontend_form_by_key_v1("match.analysis.analyze_decision"),
                issues=(FrontendValidationIssueV1(field_key=None,
                    message_key="validation.recordings.match_file"),), status=HTTPStatus.CONFLICT)
            self._match_page(active, position=active.selected_position,
                             review=True, status=HTTPStatus.CONFLICT)
        except RuntimeError as error:
            if "stale" in str(error).lower():
                self._error_page(
                    HTTPStatus.CONFLICT,
                    "State changed",
                    "The selected process-local artifact is stale.",
                )
            else:
                self._send_common_error(HTTPStatus.INTERNAL_SERVER_ERROR)
        except Exception:
            self._send_common_error(HTTPStatus.INTERNAL_SERVER_ERROR)

    @manual_delivery_operation
    def do_POST(self) -> None:
        self._native_editor_return = None
        self._bid_draft = None
        self._declaration_return_token = None
        self._declaration_draft_return = None
        self._native_declaration_values = None
        self._native_draft_deadline = None
        self._native_draft_authorization = None
        self._request_frontend = None
        self._rollout_execution_started = False
        self._match_analysis_owner = None
        self._operation_feedback_delivery = None
        self._visible_operation_feedback = None
        self._rendered_language_source = None
        self._language_return = None
        self._language_return_token = None
        self._language_only_return = False
        self._language_profile_saved = False
        try:
            try:
                parsed = urlsplit(self.path)
            except ValueError:
                self._send_common_error(HTTPStatus.BAD_REQUEST)
                return
            if not self._authorize_mutation():
                return
            if parsed.query:
                self._send_authorization_failure()
                return
            if parsed.path in UNIFIED_FRONTEND_POST_ROUTES:
                candidates = tuple(
                    definition
                    for definition in FRONTEND_FORM_REGISTRY
                    if definition.action_route == parsed.path
                )
                self._current_form_definition = candidates[0] if len(candidates) == 1 else None
                self._current_safe_values = FormValuesV1()
                self._current_form_instance = None
                self._current_match_report_id = None
            if parsed.path in FRONTEND_PROFILE_ACTION_ROUTES:
                body, content_type = self._read_body()
                self._prepare_form_submission(parsed.path, body, content_type)
                if parsed.path in {FRONTEND_PROFILE_MANAGED_LABEL_ACTION_ROUTE,
                                   FRONTEND_PROFILE_RESET_ACTION_ROUTE}:
                    with self.server.app_context.recording_deletion.lock:
                        self._profile_operation(parsed.path, body, content_type)
                else:
                    self._profile_operation(parsed.path, body, content_type)
                return
            if parsed.path in _STATEFUL_POST_ROUTES:
                if parsed.path in (*ACCOUNTING_ROUTES, *CENT_ROUTES, *MATCH_LIVE_ROUTES):
                    max_bytes = resolve_frontend_form_v1(parsed.path).body_limit
                elif parsed.path in EVENT_ROUTES:
                    max_bytes = 32768
                elif parsed.path in AUTOMATIC_POST_ROUTES:
                    max_bytes = AUTOMATIC_BODY_LIMIT
                elif parsed.path in DELETION_POST_ROUTES:
                    max_bytes = DELETION_BODY_LIMIT
                elif parsed.path == LEARNING_ADD_ROUTE or parsed.path in DEBRIEF_POST_ROUTES:
                    max_bytes = LEARNING_ENTRY_BODY_LIMIT
                elif parsed.path in CORRECTION_ROUTES:
                    max_bytes = CORRECTION_BODY_LIMIT
                elif parsed.path == MATCH_RECORDING_INPUT_ROUTE:
                    max_bytes = get_frontend_form_by_key_v1("match.recording_input").body_limit
                elif parsed.path in {"/sessions/import", "/matches/import"}:
                    max_bytes = _MANAGED_IMPORT_MAX_REQUEST_BYTES
                elif parsed.path in CARD_ENTRY_ROUTES:
                    key = ("match.cards.append_plays" if parsed.path == "/matches/cards" else
                           "session.play" if parsed.path == "/sessions/play" else "session.cards")
                    max_bytes = get_frontend_form_by_key_v1(key).body_limit
                elif parsed.path == "/learning/api/v1/operations":
                    max_bytes = LEARNING_CORPUS_WEB_MAX_REQUEST_BYTES
                elif parsed.path.startswith("/matches/api/v1/") or parsed.path in RECOVERY_ROUTES:
                    max_bytes = MATCH_CAPTURE_WEB_MAX_REQUEST_BYTES
                else:
                    max_bytes = APP_WEB_MAX_REQUEST_BYTES
                body, content_type = self._read_body(max_bytes=max_bytes)
                if parsed.path in CORRECTION_ROUTES:
                    handle_session_correction(self, parsed.path, body, content_type)
                    return
                self._prepare_form_submission(parsed.path, body, content_type)
                self._stateful_post(parsed.path, body, content_type)
                return
            if parsed.path not in GUIDED_ACTION_ROUTE_PATHS:
                if (
                    parsed.path in APP_ROUTE_PATHS
                    or parsed.path in _ASSETS
                    or parsed.path in GUIDED_DOWNLOAD_ROUTE_PATHS
                    or _is_stateful_get_route(parsed.path)
                ):
                    self._read_unsupported_body()
                    self._send_common_error(
                        HTTPStatus.METHOD_NOT_ALLOWED,
                        extra_headers=(("Allow", "GET"),),
                    )
                else:
                    self._error_page(HTTPStatus.NOT_FOUND, "Page not found", "Not found.")
                return

            body, content_type = self._read_body()
            self._prepare_form_submission(parsed.path, body, content_type)
            page = "analyze" if parsed.path in ANALYZE_ACTION_ROUTE_PATHS else "review"
            redirect = "/analyze" if page == "analyze" else "/review"
            if parsed.path in {
                ANALYZE_IMPORT_JSON_ACTION_ROUTE_PATH,
                REVIEW_IMPORT_JSON_ACTION_ROUTE_PATH,
            }:
                if content_type.split(";", 1)[0].strip().lower() != "multipart/form-data":
                    raise TypeError("Content-Type is not supported.")
                imported = parse_frontend_json_import_v1(
                    body,
                    content_type=content_type,
                    page=page,
                )
                if not imported.revision.isascii() or not imported.revision.isdecimal():
                    raise ValueError("revision must be a non-negative integer.")
                if len(imported.revision) > 1 and imported.revision.startswith("0"):
                    raise ValueError("revision must not contain leading zeroes.")
                expected_revision = int(imported.revision)
                store_frontend_import_v1(
                    self.server.app_context,
                    page=page,
                    expected_revision=expected_revision,
                    imported=imported,
                )
                self._redirect(redirect)
                return

            values = self._urlencoded_form(body, content_type)
            expected_revision = self._revision(values)
            if parsed.path == ANALYZE_RUN_GUIDED_ACTION_ROUTE_PATH:
                run_guided_analyze_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    values=values,
                )
            elif parsed.path == ANALYZE_RUN_IMPORTED_ACTION_ROUTE_PATH:
                if values:
                    raise ValueError("Run imported accepts only the revision.")
                run_imported_request_v1(
                    self.server.app_context,
                    page="analyze",
                    expected_revision=expected_revision,
                )
            elif parsed.path == ANALYZE_RESET_ACTION_ROUTE_PATH:
                if values != {"confirm_reset": ["on"]}:
                    raise ValueError("Reset requires explicit confirmation.")
                reset_workflow_v1(
                    self.server.app_context,
                    page="analyze",
                    expected_revision=expected_revision,
                )
            elif parsed.path == REVIEW_START_ACTION_ROUTE_PATH:
                if values:
                    raise ValueError("Start accepts only the revision.")
                start_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                )
            elif parsed.path == REVIEW_UPDATE_PLAYERS_ACTION_ROUTE_PATH:
                update_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    operation="players",
                    values=values,
                )
            elif parsed.path == REVIEW_UPDATE_DEAL_ACTION_ROUTE_PATH:
                update_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    operation="deal",
                    values=values,
                )
            elif parsed.path == REVIEW_UPDATE_DECLARATION_ACTION_ROUTE_PATH:
                update_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    operation="declaration",
                    values=values,
                )
            elif parsed.path == REVIEW_UPDATE_DISCARDS_ACTION_ROUTE_PATH:
                update_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    operation="discards",
                    values=values,
                )
            elif parsed.path == REVIEW_APPEND_PLAY_ACTION_ROUTE_PATH:
                update_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    operation="play",
                    values=values,
                )
            elif parsed.path == REVIEW_UNDO_PLAY_ACTION_ROUTE_PATH:
                if values:
                    raise ValueError("Undo accepts only the revision.")
                undo_review_play_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                )
            elif parsed.path == REVIEW_UPDATE_OPTIONS_ACTION_ROUTE_PATH:
                update_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                    operation="options",
                    values=values,
                )
            elif parsed.path == REVIEW_BACK_ACTION_ROUTE_PATH:
                if values:
                    raise ValueError("Back accepts only the revision.")
                back_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                )
            elif parsed.path == REVIEW_RUN_GUIDED_ACTION_ROUTE_PATH:
                if values:
                    raise ValueError("Run guided accepts only the revision.")
                run_guided_review_v1(
                    self.server.app_context,
                    expected_revision=expected_revision,
                )
            elif parsed.path == REVIEW_RUN_IMPORTED_ACTION_ROUTE_PATH:
                if values:
                    raise ValueError("Run imported accepts only the revision.")
                run_imported_request_v1(
                    self.server.app_context,
                    page="review",
                    expected_revision=expected_revision,
                )
            elif parsed.path == REVIEW_RESET_ACTION_ROUTE_PATH:
                if values != {"confirm_reset": ["on"]}:
                    raise ValueError("Reset requires explicit confirmation.")
                reset_workflow_v1(
                    self.server.app_context,
                    page="review",
                    expected_revision=expected_revision,
                )
            else:
                raise RuntimeError("Guided action route dispatch is incomplete.")
            self._redirect(redirect)
        except (
            FrontendWorkflowExecutionConflictError,
            StaleFrontendWorkflowRevisionError,
            StaleFrontendProfileGenerationError,
            FrontendProfilePersistenceConflictError,
        ) as error:
            if self._reject_registered_form(error, status=HTTPStatus.CONFLICT):
                return
            self._error_page(
                HTTPStatus.CONFLICT,
                "Form conflict",
                "This form is stale. Reload the page and try again.",
            )
        except InvalidFrontendProfileResetRequiredError as error:
            if self._reject_registered_form(error, status=HTTPStatus.CONFLICT):
                return
            self._error_page(
                HTTPStatus.CONFLICT,
                "State changed",
                "Reset the invalid local profile from About before changing local settings.",
            )
        except FrontendWorkflowValidationError as error:
            if self._reject_registered_form(
                error,
                status=HTTPStatus.BAD_REQUEST,
                issues=error.issues,
            ):
                return
            self._send_common_error(HTTPStatus.BAD_REQUEST)
        except SkatMindWorkflowError as error:
            if self._reject_registered_form(error, status=HTTPStatus.BAD_REQUEST):
                return
            self._error_page(
                HTTPStatus.BAD_REQUEST,
                "Unsupported workflow",
                "The imported SkatMind workflow is not supported on this page.",
            )
        except OverflowError as error:
            if self._reject_registered_form(
                error,
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            ):
                return
            self._error_page(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                "Upload too large",
                "The submitted request is too large.",
            )
        except TypeError as error:
            if self._reject_registered_form(
                error,
                status=HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            ):
                return
            self._error_page(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                "Unsupported content type",
                "Use the form content type shown by this page.",
            )
        except FileExistsError as error:
            if self._reject_registered_form(error, status=HTTPStatus.CONFLICT):
                return
            self._error_page(
                HTTPStatus.CONFLICT,
                "Managed item already exists",
                str(error),
            )
        except SkatMindInvariantError:
            self._send_common_error(HTTPStatus.INTERNAL_SERVER_ERROR)
        except (SkatMindError, ValueError) as error:
            if self._reject_registered_form(error, status=HTTPStatus.BAD_REQUEST):
                return
            path = urlsplit(self.path).path
            if path in _STATEFUL_POST_ROUTES:
                self._send_common_error(HTTPStatus.BAD_REQUEST)
            else:
                self._error_page(
                    HTTPStatus.BAD_REQUEST,
                    "Input validation",
                    "The submitted form could not be validated.",
                )
        except OSError:
            self._error_page(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                "Filesystem error",
                "A local filesystem operation failed.",
            )
        except Exception:
            self._send_common_error(HTTPStatus.INTERNAL_SERVER_ERROR)

    def _unsupported_method(self) -> None:
        try:
            parsed = urlsplit(self.path)
            method = self.command
            if method in _MUTATION_METHODS:
                if not self._authorize_mutation():
                    return
            elif not self._host_is_valid() or not self._cookie_is_valid():
                self._send_authorization_failure()
                return
            if parsed.query:
                self._send_authorization_failure()
                return
            known_paths = (
                set(APP_ROUTE_PATHS)
                | set(_ASSETS)
                | set(GUIDED_ACTION_ROUTE_PATHS)
                | set(GUIDED_DOWNLOAD_ROUTE_PATHS)
                | set(_STATEFUL_POST_ROUTES)
                | set(FRONTEND_PROFILE_ACTION_ROUTES)
            )
            if parsed.path not in known_paths and not _is_stateful_get_route(parsed.path):
                self._error_page(HTTPStatus.NOT_FOUND, "Page not found", "Not found.")
                return
            if method in _BODY_METHODS:
                self._read_unsupported_body()
            allow = (
                "POST"
                if parsed.path in GUIDED_ACTION_ROUTE_PATHS
                or parsed.path in _STATEFUL_POST_ROUTES
                or parsed.path in FRONTEND_PROFILE_ACTION_ROUTES
                else "GET"
            )
            self._send_common_error(
                HTTPStatus.METHOD_NOT_ALLOWED,
                extra_headers=(("Allow", allow),),
            )
        except OverflowError:
            self._send_common_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except TypeError:
            self._send_common_error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        except ValueError:
            self._send_common_error(HTTPStatus.BAD_REQUEST)
        except Exception:
            self._send_common_error(HTTPStatus.INTERNAL_SERVER_ERROR)

    do_CONNECT = _unsupported_method
    do_DELETE = _unsupported_method
    do_HEAD = _unsupported_method
    do_OPTIONS = _unsupported_method
    do_PATCH = _unsupported_method
    do_PUT = _unsupported_method
    do_TRACE = _unsupported_method


def start_app_web_server_v1(
    context: AppWebContextV1,
    *,
    port: int = 0,
    token: str | None = None,
) -> SkatMindAppWebServerV1:
    return SkatMindAppWebServerV1(context, port=port, token=token)


def serve_app_web_in_thread_v1(server: SkatMindAppWebServerV1) -> threading.Thread:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
