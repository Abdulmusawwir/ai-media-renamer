"""Pydantic request/response schemas for the v2 backend API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    """Payload to start an analysis run (POST or WS init message)."""

    files: list[str] = Field(default_factory=list)
    profile: str | None = None
    settings: dict[str, Any] = Field(default_factory=dict)


class AnalyzeCancel(BaseModel):
    """A control message sent over the WS to cancel the running analysis."""

    action: str = "cancel"


class StagingBulkRequest(BaseModel):
    """Apply a bulk edit to selected staged rows."""

    selected: list[str] = Field(default_factory=list)
    updates: dict[str, Any] = Field(default_factory=dict)


class CommitRequest(BaseModel):
    """Payload to commit staged assets to disk."""

    assets: list[dict[str, Any]] = Field(default_factory=list)
    target_dir: str | None = None
    sort_folders: bool = True
    skip_rename: bool = False
    skip_metadata: bool = False


class CommitPreviewRequest(BaseModel):
    """Payload to preview commit destinations without moving anything."""

    assets: list[dict[str, Any]] = Field(default_factory=list)
    target_dir: str | None = None
    sort_folders: bool = True
    skip_rename: bool = False


class ConfigPutRequest(BaseModel):
    """Partial config patch merged into the engine config."""

    patch: dict[str, Any] = Field(default_factory=dict)


class StagingImportRequest(BaseModel):
    """Import staging rows from CSV text."""

    csv: str = ""


class ThumbnailRequest(BaseModel):
    """Request a regenerated preview thumbnail for a staged file."""

    path: str = ""


class ModelsDownloadRequest(BaseModel):
    """Request to download a model by name."""

    model: str = ""


class SetupStartRequest(BaseModel):
    """Use cases selected in the in-app setup wizard."""

    profile: list[str] = Field(default_factory=list)


class RollbackRequest(BaseModel):
    """Rollback request — body is optional; batch_id targets a specific batch."""

    batch_id: str | None = None


class SessionCreateRequest(BaseModel):
    """Create a session from the current staging set."""

    settings: dict[str, Any] = Field(default_factory=dict)


class EnvironmentResponse(BaseModel):
    """Tool/service availability snapshot (one key per ``check_environment``).

    Fields are required (no defaults) on purpose: the route always sends them,
    and defaults would make every property optional in the generated TS types.
    """

    ffmpeg: bool
    exiftool: bool
    llamacpp_running: bool
    model_available: bool
    text_model_available: bool
    vision_models: list[str]
    text_models: list[str]
    errors: list[str]


class ModelCatalogEntry(BaseModel):
    """One model in the configured provider catalog."""

    provider: str
    name: str


class ModelsResponse(BaseModel):
    """Available models and providers."""

    providers: list[str]
    current_provider: str
    models: list[str]
    catalog: list[ModelCatalogEntry]


class RunError(BaseModel):
    """One per-asset failure recorded on an analysis run."""

    name: str
    error: str


class RunState(BaseModel):
    """Last analysis run identity/state, exposed on GET /api/staging.

    A client whose socket dropped probes this by run id to decide whether
    ITS run finished instead of adopting whatever staging contains.
    """

    id: str
    status: str
    processed: int
    total: int
    errors: list[RunError]


class StagingResponse(BaseModel):
    """GET /api/staging - staged rows plus the last analysis run state."""

    assets: list[dict[str, Any]]
    count: int
    run: RunState | None


class StagingSaveResponse(BaseModel):
    """PUT /api/staging - number of rows saved."""

    count: int


class SessionInfo(BaseModel):
    """One saved session file as listed by GET /api/sessions."""

    path: str
    created: str
    asset_count: int


class SessionsListResponse(BaseModel):
    """GET /api/sessions - saved session files (newest first)."""

    sessions: list[SessionInfo]


class SessionLoadResponse(BaseModel):
    """GET /api/sessions/{session_id} - restored staging summary."""

    loaded: str
    asset_count: int
    settings: dict[str, Any]


class BrowseFolderEntry(BaseModel):
    """One subfolder in a browse listing."""

    name: str
    path: str
    kind: str


class BrowseFileEntry(BaseModel):
    """One file in a browse listing, with media-kind flags."""

    name: str
    path: str
    kind: str
    is_media: bool
    size: int


class BrowseResponse(BaseModel):
    """GET /api/browse - one folder's listing (optionally paged/searched).

    Fields are required (no defaults) on purpose: the route always sends them,
    and defaults would make every property optional in the generated TS types.
    """

    path: str
    parent: str | None
    drives: list[str]
    folders: list[BrowseFolderEntry]
    files: list[BrowseFileEntry]
    total_folders: int
    total_files: int
    truncated: bool
    scanned_capped: bool
