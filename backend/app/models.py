"""API, plan, approval and action schemas. All external input passes through these."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Mode = Literal["creative", "survival"]
PlanStatus = Literal["draft", "approved", "archived"]
StepStatus = Literal["pending", "in_progress", "completed", "failed", "blocked", "skipped"]
RiskLevel = Literal["low", "medium", "high", "critical"]
JobStatus = Literal["queued", "running", "waiting_approval", "paused", "stopped", "completed", "failed", "interrupted"]
ApprovalStatus = Literal["pending", "approved", "rejected", "expired"]
SuggestionStatus = Literal["new", "accepted", "rejected", "edited"]

MODEL_CONFIG = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectCreate(BaseModel):
    model_config = MODEL_CONFIG

    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=6000)
    mode: Mode = "creative"
    footprint_w: int = Field(default=9, ge=3, le=41)
    footprint_d: int = Field(default=9, ge=3, le=41)
    height: int = Field(default=6, ge=3, le=40)
    style: str = Field(default="", max_length=120)
    palette_pref: str = Field(default="", max_length=400)
    complexity: Literal["simple", "balanced", "detailed"] = "balanced"
    material_restrictions: str = Field(default="", max_length=1000)
    protected_structures: str = Field(default="", max_length=1000)
    notes: str = Field(default="", max_length=2000)

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("Project name is required")
        return v


class ProjectUpdate(BaseModel):
    model_config = MODEL_CONFIG

    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=6000)
    mode: Mode | None = None
    footprint_w: int | None = Field(default=None, ge=3, le=41)
    footprint_d: int | None = Field(default=None, ge=3, le=41)
    height: int | None = Field(default=None, ge=3, le=40)
    style: str | None = Field(default=None, max_length=120)
    palette_pref: str | None = Field(default=None, max_length=400)
    complexity: Literal["simple", "balanced", "detailed"] | None = None
    material_restrictions: str | None = Field(default=None, max_length=1000)
    protected_structures: str | None = Field(default=None, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)


class PlanReviseRequest(BaseModel):
    model_config = MODEL_CONFIG

    instruction: str = Field(min_length=2, max_length=1000)


class PlanPatchRequest(BaseModel):
    model_config = MODEL_CONFIG

    title: str | None = Field(default=None, min_length=1, max_length=120)
    interpretation: str | None = Field(default=None, max_length=4000)
    style: str | None = Field(default=None, max_length=120)
    footprint_w: int | None = Field(default=None, ge=3, le=41)
    footprint_d: int | None = Field(default=None, ge=3, le=41)
    height: int | None = Field(default=None, ge=3, le=40)
    palette_names: list[str] | None = Field(default=None, max_length=24)
    notes: str | None = Field(default=None, max_length=2000)


class Evidence(BaseModel):
    model_config = MODEL_CONFIG

    label: str
    source: Literal["image-analysis", "provider-vision", "inference", "local-analysis"]
    detail: str


class Dimensions(BaseModel):
    model_config = MODEL_CONFIG

    width: int = Field(ge=3, le=41)
    depth: int = Field(ge=3, le=41)
    height: int = Field(ge=3, le=40)
    approximate: bool = True
    note: str = "Approximate footprint and height. Exact hidden dimensions cannot be read from an image."


class PaletteEntry(BaseModel):
    model_config = MODEL_CONFIG

    material: str
    minecraft_id: str
    role: str
    creative_slot: int = Field(ge=1, le=9)
    survival_slot: int = Field(default=1, ge=1, le=9)
    notes: str = ""


class Recipe(BaseModel):
    model_config = MODEL_CONFIG

    station: str = "Crafting Table"
    ingredients: list[dict[str, Any]] = Field(default_factory=list)
    output_quantity: int = 1
    steps: str = ""


class MaterialRequirement(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    material_id: str
    name: str
    required: int = Field(ge=0, le=100000)
    unit: str = "blocks"
    role: Literal["finish", "input", "utility"] = "finish"
    category: Literal["block", "processed", "raw", "utility", "lighting"] = "block"
    visually_confirmed: int | None = Field(default=None, ge=0)
    user_confirmed: int | None = Field(default=None, ge=0)
    estimated_quantity: int | None = Field(default=None, ge=0)
    confirmed_quantity: int = Field(default=0, ge=0)
    remaining: int = Field(default=0, ge=0)
    gathering_method: str = ""
    tools: list[str] = Field(default_factory=list)
    recipe: Recipe | None = None
    processing: str = ""
    substitutes: list[dict[str, str]] = Field(default_factory=list)
    pending_substitute: dict[str, str] | None = None
    priority: int = Field(default=2, ge=1, le=5)
    intended_use: str = ""
    phase_id: str = ""
    reserve: int = 0
    derived_for: str | None = None
    status: str = "Needed"
    requires_approval: bool = False
    blocked_reason: str | None = None
    freshness: str = "estimate"
    source: str = "plan"


class MaterialUpdateRequest(BaseModel):
    model_config = MODEL_CONFIG

    user_confirmed: int | None = Field(default=None, ge=0, le=100000)
    visually_confirmed: int | None = Field(default=None, ge=0, le=100000)
    estimated_quantity: int | None = Field(default=None, ge=0, le=100000)
    substitute_material_id: str | None = Field(default=None, min_length=1, max_length=60)
    substitute_name: str | None = Field(default=None, min_length=1, max_length=80)
    blocked_reason: str | None = Field(default=None, max_length=300)
    clear_blocked: bool = False


class ActionProposal(BaseModel):
    """Strict allowlisted action. The AI may propose these; only the engine runs them."""

    model_config = MODEL_CONFIG

    action_id: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_\-]+$")
    action_type: str = Field(min_length=2, max_length=40)
    parameters: dict[str, Any] = Field(default_factory=dict)
    preconditions: list[str] = Field(default_factory=list, max_length=12)
    expected_result: str = Field(default="", max_length=400)
    verification_required: bool = True
    risk_level: RiskLevel = "low"
    requires_approval: bool = False
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    description: str = Field(default="", max_length=500)
    reason: str = ""
    expected_outcome: str = ""
    reversibility: str = "reversible"
    changes_design: bool = False
    guided_aim: bool = False
    target_hint: str = ""
    location_hint: str = ""
    scope: str = "one bounded action"


class PlanStep(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    phase_id: str
    order: int = Field(ge=0)
    title: str
    description: str = ""
    action: ActionProposal | None = None
    repeat: int = Field(default=1, ge=1, le=64)
    guided_aim: bool = False
    target_hint: str = ""
    status: StepStatus = "pending"
    completed_iterations: int = Field(default=0, ge=0)
    requires_approval: bool = False
    approval_reason: str = ""
    verification_criteria: list[str] = Field(default_factory=list)


class Phase(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    title: str
    description: str = ""
    order: int = Field(ge=0)
    kind: Literal["preparation", "build", "inspection", "gathering"] = "build"
    status: Literal["pending", "in_progress", "completed", "blocked"] = "pending"
    dependencies: list[str] = Field(default_factory=list)


class PlanRevision(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    source: str
    instruction: str
    summary: str
    created_at: str


class Plan(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    project_id: str
    version: int = 1
    status: PlanStatus = "draft"
    title: str
    prompt: str
    mode: Mode
    design_interpretation: str
    reference_summary: list[Evidence] = Field(default_factory=list)
    visual_details: list[Evidence] = Field(default_factory=list)
    inferred_details: list[Evidence] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    dimensions: Dimensions
    layout: str
    entrance: str
    structural_elements: list[str] = Field(default_factory=list)
    roof: str
    palette: list[PaletteEntry]
    materials: list[MaterialRequirement]
    phases: list[Phase]
    steps: list[PlanStep]
    dependencies: list[str] = Field(default_factory=list)
    tools_equipment: list[str] = Field(default_factory=list)
    safety_considerations: list[str]
    verification_criteria: list[str]
    revisions: list[PlanRevision] = Field(default_factory=list)
    gathering_plan: list[dict[str, Any]] = Field(default_factory=list)
    materials_ready: bool = False
    approved_at: str | None = None
    approved_by: str | None = None
    approval_note: str = ""
    completed_at: str | None = None
    completion_note: str = ""
    provider_used: str = "mock"
    construction_mode: str = "exact"
    orientation: str = "south"
    origin: dict[str, int] = Field(default_factory=lambda: {"x": 0, "y": 0, "z": 0})
    bounds: dict[str, Any] | None = None
    variant: str = "house"
    blueprint_id: str | None = None
    blueprint_version: int | None = None
    blueprint_hash: str | None = None
    blueprint_meta: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""

    def approval_fingerprint(self) -> str:
        """Content that must not change after approval without re-approval."""
        payload = self.model_dump(exclude={"approved_at", "approved_by", "approval_note", "updated_at", "materials_ready", "completed_at", "completion_note"})
        # Progress markers change while an approved job runs and must not invalidate approval.
        for step in payload.get("steps", []):
            step.pop("status", None)
            step.pop("completed_iterations", None)
        for phase in payload.get("phases", []):
            phase.pop("status", None)
        import hashlib
        import json

        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class Suggestion(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    project_id: str
    dedupe_key: str
    status: SuggestionStatus = "new"
    title: str
    what: str
    why: str
    expected_visual: str
    material_impact: str
    approval_required: bool
    plan_can_proceed: bool
    category: str = "design"
    phase_id: str | None = None
    proposed_steps: list[dict[str, Any]] = Field(default_factory=list)
    palette_additions: list[dict[str, Any]] = Field(default_factory=list)
    material_changes: list[dict[str, Any]] = Field(default_factory=list)
    created_at: str
    updated_at: str
    edited: bool = False


class Approval(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    project_id: str
    job_id: str | None = None
    step_id: str | None = None
    action_id: str | None = None
    kind: Literal["worksite", "action", "aim", "view_change", "gathering", "substitution"]
    status: ApprovalStatus = "pending"
    title: str
    proposed_action: str
    reason: str
    expected_outcome: str
    location: str = "Unknown"
    risk_level: RiskLevel = "medium"
    reversibility: str = "reversible"
    scope: str = "one bounded action"
    changes_design: bool = False
    attestation_required: str | None = None
    created_at: str
    decided_at: str | None = None
    decision_note: str = ""
    attestation_confirmed: bool = False


class ApprovalDecision(BaseModel):
    model_config = MODEL_CONFIG

    attestation_confirmed: bool = False
    note: str = Field(default="", max_length=500)


class Checkpoint(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    version: int = 1
    project_id: str
    job_id: str
    mode: Mode
    phase_id: str | None = None
    current_step_id: str | None = None
    current_step_index: int = 0
    repeat_index: int = 0
    repeat_total: int = 1
    completed_step_ids: list[str] = Field(default_factory=list)
    remaining_step_ids: list[str] = Field(default_factory=list)
    current_task: str = ""
    last_verified_action: str = ""
    last_action: dict[str, Any] | None = None
    verification: dict[str, Any] | None = None
    screenshot_id: str | None = None
    observations: dict[str, Any] = Field(default_factory=dict)
    safety_state: str = "idle"
    pending_approvals: list[dict[str, Any]] = Field(default_factory=list)
    timestamp: str


class Job(BaseModel):
    model_config = MODEL_CONFIG

    id: str
    project_id: str
    plan_id: str
    kind: Literal["build", "gather"] = "build"
    mode: Mode
    status: JobStatus = "queued"
    plan_version: int = 1
    current_phase_id: str | None = None
    current_step_id: str | None = None
    current_step_index: int = 0
    repeat_index: int = 0
    step_index: int = 0
    verified_actions: int = 0
    completed_step_ids: list[str] = Field(default_factory=list)
    started_at: str = ""
    updated_at: str = ""
    ended_at: str | None = None
    pause_reason: str = ""
    last_verified_action: str = ""
    last_verification: dict[str, Any] | None = None
    manual_since_pause: bool = False
    recovered_from_checkpoint: bool = False
    total_actions_planned: int = 0
    errors: int = 0
    current_task: str = ""


# ---------- request bodies ------------------------------------------------


class ChatRequest(BaseModel):
    model_config = MODEL_CONFIG

    message: str = Field(min_length=1, max_length=2000)
    source: Literal["text", "voice"] = "text"
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class ApprovalAction(BaseModel):
    model_config = MODEL_CONFIG

    attestation_confirmed: bool = False
    note: str = Field(default="", max_length=500)


class ResumeRequest(BaseModel):
    model_config = MODEL_CONFIG

    confirm: bool = False
    note: str = Field(default="", max_length=500)


class ScreenshotRequest(BaseModel):
    model_config = MODEL_CONFIG

    project_id: str | None = None
    window_id: int | None = Field(default=None, ge=1)


class CaptureTargetRequest(BaseModel):
    model_config = MODEL_CONFIG

    window_id: int | None = Field(default=None, ge=1)


class AutoBuildConfig(BaseModel):
    model_config = MODEL_CONFIG

    enabled: bool = False
    x: float = Field(default=0.0, ge=-30000000, le=30000000)
    y: float = Field(default=0.0, ge=-2000, le=2000)
    z: float = Field(default=0.0, ge=-30000000, le=30000000)
    yaw: float = Field(default=0.0, ge=-360, le=360)
    pitch: float = Field(default=0.0, ge=-90, le=90)
    degrees_per_pixel: float = Field(default=0.15, ge=0.01, le=5.0)


class MovementStartRequest(BaseModel):
    project_id: str | None = None
    direction: Literal["forward", "back", "left", "right", "ascend", "descend"]
    duration_ms: int = Field(default=700, ge=50, le=1200)


class LookRequest(BaseModel):
    project_id: str | None = None
    dx: int = Field(default=0, ge=-300, le=300)
    dy: int = Field(default=0, ge=-220, le=220)

    @model_validator(mode="after")
    def not_zero(self) -> "LookRequest":
        if self.dx == 0 and self.dy == 0:
            raise ValueError("Look request must change x or y")
        return self


class SuggestionEditRequest(BaseModel):
    model_config = MODEL_CONFIG

    title: str | None = Field(default=None, min_length=1, max_length=140)
    what: str | None = Field(default=None, min_length=1, max_length=800)
    why: str | None = Field(default=None, min_length=1, max_length=800)
    expected_visual: str | None = Field(default=None, max_length=800)
    material_impact: str | None = Field(default=None, max_length=400)


class SuggestionAskRequest(BaseModel):
    model_config = MODEL_CONFIG

    question: str = Field(default="Why do you suggest this?", max_length=400)


class ProviderSettingsUpdate(BaseModel):
    model_config = MODEL_CONFIG

    active_provider: Literal["mock", "freebuff", "nvidia", "ollama", "openai_compatible"] | None = None
    model: str | None = Field(default=None, max_length=120)
    base_url: str | None = Field(default=None, max_length=300)
    api_key: str | None = Field(default=None, max_length=400)
    deny_external_images: bool | None = None
    allow_external_images: bool | None = None
    supports_vision: bool | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=1.5)
    timeout_seconds: float | None = Field(default=None, ge=3.0, le=120.0)
    ollama_supports_vision: bool | None = None
    freebuff_model: str | None = Field(default=None, max_length=120)
    nvidia_model: str | None = Field(default=None, max_length=120)
    nvidia_supports_vision: bool | None = None
    openai_model: str | None = Field(default=None, max_length=120)
    openai_base_url: str | None = Field(default=None, max_length=300)
    openai_supports_vision: bool | None = None


class SettingsUpdate(BaseModel):
    model_config = MODEL_CONFIG

    personality: Literal["friendly_builder", "technical_architect", "creative_companion", "quiet_assistant"] | None = None
    conversation_mode: Literal["conversational", "building_companion", "quiet"] | None = None
    suggestion_interval_seconds: int | None = Field(default=None, ge=0, le=3600)
    screenshot_interval_seconds: float | None = Field(default=None, ge=0.5, le=10.0)
    browser_disconnect_grace_seconds: float | None = Field(default=None, ge=2.0, le=60.0)
    screenshot_retention: int | None = Field(default=None, ge=10, le=500)
    external_images_consent: bool | None = None
    voice_tts_enabled: bool | None = None
    voice_muted: bool | None = None
    voice_auto_speak: bool | None = None
    voice_rate: float | None = Field(default=None, ge=0.5, le=2.0)
    voice_pitch: float | None = Field(default=None, ge=0.5, le=2.0)
    voice_volume: float | None = Field(default=None, ge=0.0, le=1.0)
    voice_name: str | None = Field(default=None, max_length=120)
    speech_lang: str | None = Field(default=None, max_length=20)
    spoken_length: Literal["short", "normal", "detailed"] | None = None
    continuous_listening: bool | None = None
    controller_backend: Literal["macos", "fake"] | None = None
    calibration: dict[str, float] | None = None
    selected_game_app: str | None = None


class VoiceStateUpdate(BaseModel):
    model_config = MODEL_CONFIG

    state: Literal["idle", "listening", "recognizing", "speaking", "error", "unsupported"]
    detail: str = Field(default="", max_length=300)


class CalibrationPoint(BaseModel):
    model_config = MODEL_CONFIG

    name: Literal["creative_search", "creative_first_result"]
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)


class RecoverRequest(BaseModel):
    model_config = MODEL_CONFIG

    confirm_world: bool
    note: str = Field(default="", max_length=500)


class PairRequest(BaseModel):
    model_config = MODEL_CONFIG

    code: str = Field(min_length=4, max_length=20)
    device_name: str = Field(default="Local browser", max_length=60)


class ReferenceAnalysis(BaseModel):
    """Structured output expected from any vision-capable provider."""

    model_config = ConfigDict(extra="ignore")

    visible_details: list[str] = Field(default_factory=list)
    inferred_details: list[str] = Field(default_factory=list)
    palette_suggestions: list[str] = Field(default_factory=list)
    style: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    notes: str = ""


class ProviderTestRequest(BaseModel):
    model_config = MODEL_CONFIG

    provider_id: str | None = None


class PlanApproveRequest(BaseModel):
    model_config = MODEL_CONFIG

    note: str = Field(default="", max_length=500)


class ProviderChatResult(BaseModel):
    model_config = MODEL_CONFIG

    text: str
    provider: str
    model: str
    latency_ms: int = 0
    usage: dict[str, Any] = Field(default_factory=dict)


# ---------- voxel blueprint & terrain requests ------------------------------


class BlueprintDimensions(BaseModel):
    model_config = MODEL_CONFIG

    width: int = Field(ge=3, le=41)
    height: int = Field(ge=3, le=40)
    depth: int = Field(ge=3, le=41)


class CoordinateCorner(BaseModel):
    model_config = MODEL_CONFIG

    x: int
    y: int
    z: int


class TerrainOptions(BaseModel):
    model_config = MODEL_CONFIG

    footprint_origin: dict[str, int] | None = None
    max_cut: int = Field(default=0, ge=0, le=5000)
    max_fill: int | None = Field(default=None, ge=0, le=50000)
    floor_offset: int = Field(default=1, ge=0, le=4)
    strategy: Literal["stepped_fill", "support_pillars"] = "stepped_fill"
    orientation: Literal["north", "south", "east", "west"] | None = None


class ChecklistProgressUpdate(BaseModel):
    model_config = MODEL_CONFIG

    material_id: str = Field(min_length=1, max_length=80)
    gathered: int = Field(ge=0, le=1_000_000)


class BlueprintGenerateRequest(BaseModel):
    model_config = MODEL_CONFIG

    description: str | None = Field(default=None, max_length=6000)
    construction_mode: Literal["exact", "terrain"] = "exact"
    dimensions: BlueprintDimensions | None = None
    width: int | None = Field(default=None, ge=3, le=41)
    depth: int | None = Field(default=None, ge=3, le=41)
    height: int | None = Field(default=None, ge=3, le=40)
    orientation: Literal["north", "south", "east", "west"] | None = None
    front: Literal["north", "south", "east", "west"] | None = None
    corner_a: CoordinateCorner | None = None
    corner_b: CoordinateCorner | None = None
    height_override: int | None = Field(default=None, ge=3, le=40)
    palette: list[str] | None = Field(default=None, max_length=9)
    variant: str | None = Field(default=None, max_length=40)
    style: str | None = Field(default=None, max_length=120)
    roof_style: Literal["stepped", "flat"] | None = None
    detail: Literal["simple", "balanced", "detailed"] | None = None
    use_ai: bool = False
    terrain: TerrainOptions | None = None


class BlueprintBlockEdit(BaseModel):
    model_config = MODEL_CONFIG

    x: int
    y: int
    z: int
    material_id: str | None = Field(default=None, max_length=80)
    role: str | None = Field(default=None, max_length=40)


class BlueprintEditRequest(BaseModel):
    model_config = MODEL_CONFIG

    add_blocks: list[BlueprintBlockEdit] = Field(default_factory=list, max_length=200)
    remove_blocks: list[BlueprintBlockEdit] = Field(default_factory=list, max_length=200)
    set_blocks: list[BlueprintBlockEdit] = Field(default_factory=list, max_length=200)
    replace_material: dict[str, str] | None = None
    dimensions: BlueprintDimensions | None = None
    orientation: Literal["north", "south", "east", "west"] | None = None
    palette: list[str] | None = Field(default=None, max_length=9)
    note: str = Field(default="", max_length=300)


class BlueprintRegenerateRequest(BaseModel):
    model_config = MODEL_CONFIG

    scope: Literal["all", "layer", "section", "palette", "roof", "foundation"] = "all"
    layer: int | None = Field(default=None, ge=0, le=39)
    section: Literal["foundation", "structure", "walls", "roof", "details"] | None = None
    palette: list[str] | None = Field(default=None, max_length=9)
    orientation: Literal["north", "south", "east", "west"] | None = None
    dimensions: BlueprintDimensions | None = None
    roof_style: Literal["stepped", "flat"] | None = None
    note: str = Field(default="", max_length=300)


class TerrainLocation(BaseModel):
    model_config = MODEL_CONFIG

    x: int | None = None
    y: int | None = None
    z: int | None = None
    world: str = Field(default="", max_length=80)
    front: Literal["north", "south", "east", "west"] | None = None
    verified: bool = False
    source: Literal["manual", "user-confirmed", "unknown"] = "manual"
    note: str = Field(default="", max_length=300)


class TerrainUpdateRequest(BaseModel):
    model_config = MODEL_CONFIG

    observations: list[dict[str, Any]] | None = Field(default=None, max_length=5000)
    protected_areas: list[dict[str, Any]] | None = Field(default=None, max_length=500)
    location: TerrainLocation | None = None
    footprint_origin: dict[str, int] | None = None
    max_cut: int | None = Field(default=None, ge=0, le=5000)
    max_fill: int | None = Field(default=None, ge=0, le=50000)
    floor_offset: int | None = Field(default=None, ge=0, le=4)
    strategy: Literal["stepped_fill", "support_pillars"] | None = None


class LocationCaptureRequest(BaseModel):
    model_config = MODEL_CONFIG

    position: dict[str, int] | None = None
    world: str = Field(default="", max_length=80)
    front: Literal["north", "south", "east", "west"] = "south"
    verified: bool = False
    note: str = Field(default="", max_length=300)


class TerrainEvaluateRequest(BaseModel):
    model_config = MODEL_CONFIG

    width: int = Field(ge=1, le=41)
    depth: int = Field(ge=1, le=41)
    orientation: Literal["north", "south", "east", "west"] = "south"
    center: dict[str, int] | None = None
    max_slope: int = Field(default=4, ge=0, le=40)
