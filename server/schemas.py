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
    skip_models: bool = False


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
    # Whether the configured model can read images; None when unknown
    # (server down, or no model configured on an external server).
    active_vision: bool | None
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


class AnalysisResumeSummary(BaseModel):
    """GET /api/analysis/resume - what is left of an interrupted analysis run.

    ``remaining`` is the unprocessed tail of the journal's input list (the
    client seeds its queue with exactly these paths); ``changed`` lists files
    whose size/mtime no longer match what the journal recorded.
    """

    run_id: str
    started_at: str
    total: int
    processed: int
    remaining: list[str]
    changed: list[str]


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


class CommitAssetResult(BaseModel):
    """One per-asset outcome in POST /api/commit (aligned with request order)."""

    status: str
    new_path: str | None
    error: str | None


class CommitResponse(BaseModel):
    """POST /api/commit - summary counts plus structured per-asset results.

    ``results`` keeps the legacy per-asset strings for older clients; ``assets``
    is the structured truth (status/new_path/error) in the same order.
    """

    committed: int
    moved_metadata_failed: int
    already_committed: int
    failed: int
    batch_id: str | None
    results: list[str]
    assets: list[CommitAssetResult]


class CommitPreviewEntry(BaseModel):
    """One predicted commit destination in POST /api/commit/preview."""

    original_name: str
    original_path: str
    staged_name: str
    category: str
    destination: str | None
    status: str
    error: str | None


class CommitPreviewCounts(BaseModel):
    """Per-status totals in a commit preview."""

    ready: int
    already_committed: int
    missing_source: int
    invalid: int
    source_changed: int


class CommitPreviewResponse(BaseModel):
    """POST /api/commit/preview - predicted destinations and status counts."""

    assets: list[CommitPreviewEntry]
    counts: CommitPreviewCounts
    total: int


class RollbackResponse(BaseModel):
    """POST /api/rollback - restored/failed counts and per-file errors."""

    ok: bool
    restored: int
    failed: int
    errors: list[str]
    batch_id: str | None
    restored_paths: list[str]


class RollbackBatchSummary(BaseModel):
    """One undoable commit batch in GET /api/rollback/batches."""

    batch_id: str
    timestamp: str
    target_dir: str
    count: int


class RollbackBatchesResponse(BaseModel):
    """GET /api/rollback/batches - undoable batches (newest first)."""

    batches: list[RollbackBatchSummary]


class SetupUseCase(BaseModel):
    """One selectable use case in GET /api/setup/plan."""

    key: str
    label: str
    desc: str
    needs: list[str]


class SetupInstalled(BaseModel):
    """Which setup dependencies are already present on this machine."""

    llamacpp: bool
    ffmpeg: bool
    exiftool: bool


class SetupLocalModel(BaseModel):
    """A model already on this machine, usable without downloading anything."""

    id: str
    name: str
    vision: bool
    ctx: int | None = None
    source: str
    folder: str = ""


class SetupPlanResponse(BaseModel):
    """GET /api/setup/plan - use cases, needs, recommendations, disk space."""

    use_cases: list[SetupUseCase]
    needs: list[str]
    recommendations: dict[str, str]
    installed: SetupInstalled
    disk_free_bytes: int | None
    local_models: list[SetupLocalModel] = Field(default_factory=list)


class DiagnosticsLogFile(BaseModel):
    """Tail of one log file inside the diagnostics bundle."""

    file: str
    lines: list[str]


class DiagnosticsResponse(BaseModel):
    """GET /api/diagnostics - paste-safe support bundle."""

    version: str
    environment: EnvironmentResponse
    config: dict[str, Any]
    disk_free_bytes: int | None
    recent_logs: list[DiagnosticsLogFile]


class StagingBulkResponse(BaseModel):
    """POST /api/staging/bulk - number of staged rows the edit matched."""

    applied: int


class StagingImportResponse(BaseModel):
    """POST /api/staging/import - rows imported plus CSV warnings."""

    imported: int
    warnings: list[str]


class ModelDownloadStatus(BaseModel):
    """GET /api/models/{name}/download-status - progress for one model."""

    state: str
    downloaded: int
    total: int | None
    error: str | None


class ModelFit(BaseModel):
    """Pre-load estimate of whether a model suits this machine."""

    level: str
    message: str
    speed: str = ""
    model_mb: float = 0
    mmproj_mb: float = 0
    kv_mb: float = 0
    required_mb: float = 0
    vram_mb: int = 0
    ram_mb: int = 0


class ModelMetadata(BaseModel):
    """GGUF header facts shown on a model row (architecture, experts, context)."""

    architecture: str = ""
    expert_count: int = 0
    expert_used_count: int = 0
    context_length: int = 0


class InstalledModelEntry(BaseModel):
    """One GGUF discovered on disk."""

    name: str
    path: str
    size_bytes: int
    vision: bool
    mmproj: str | None = None
    active: bool = False
    fit: ModelFit | None = None
    metadata: ModelMetadata | None = None


class LauncherProfile(BaseModel):
    """A ``llama-server`` command line recovered from a launcher script."""

    id: str
    name: str
    alias: str = ""
    source: str
    source_name: str = ""
    model_path: str
    mmproj_path: str | None = None
    ctx: int | None = None
    extra_args: str = ""
    server_exe: str = ""
    vision: bool = False
    available: bool = True
    warnings: list[str] = Field(default_factory=list)
    fit: ModelFit | None = None
    metadata: ModelMetadata | None = None


class GpuInfo(BaseModel):
    """One detected GPU."""

    name: str
    vram_mb: int


class HardwareInfo(BaseModel):
    """Detected GPU VRAM and system RAM, for the fit estimate."""

    gpus: list[GpuInfo] = Field(default_factory=list)
    vram_total_mb: int = 0
    ram_mb: int = 0


class LlamaCppBinary(BaseModel):
    """A ``llama-server`` binary found on this machine."""

    found: bool
    path: str = ""
    source: str = ""


class ActiveLocalModel(BaseModel):
    """The model the llama.cpp runtime is configured to load."""

    name: str
    path: str
    mmproj: str | None = None
    vision: bool = False
    alias: str = ""


class LocalModelServer(BaseModel):
    """Whether llama-server answers, and whether this app owns the process."""

    running: bool
    owned: bool
    base_url: str
    # False when base_url points at another machine: local hardware hints
    # (VRAM/RAM/fit) do not describe that server.
    local: bool = True


class InstalledModelsResponse(BaseModel):
    """GET /api/models/installed - discovered GGUFs, launcher profiles and hardware."""

    model_dir: str
    models: list[InstalledModelEntry]
    profiles: list[LauncherProfile] = Field(default_factory=list)
    active: ActiveLocalModel | None = None
    server: LocalModelServer
    llamacpp: LlamaCppBinary
    hardware: HardwareInfo


class ModelActivateRequest(BaseModel):
    """POST /api/models/activate - use a GGUF or a launcher profile."""

    profile_id: str = ""
    gguf_path: str = ""
    mmproj_path: str | None = None
    alias: str = ""
    ctx: int | None = None
    extra_args: str | None = None
    server_exe: str | None = None
    vision: bool | None = None


class ModelActivateStatus(BaseModel):
    """Activation progress: POST starts it, GET /activate-status polls it."""

    state: str
    message: str = ""
    model: str = ""
    vision: bool = False
    restarted: bool = False
    log_tail: str = ""
    started_at: float | None = None
    finished_at: float | None = None
    duration_ms: int | None = None


class ModelTestResponse(BaseModel):
    """POST /api/models/test - one tiny prompt against the running model."""

    ok: bool
    model: str = ""
    json_valid: bool = False
    latency_ms: int | None = None
    reply: str = ""
    error: str | None = None
