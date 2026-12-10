from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class JobOut(BaseModel):
    id: str
    document_id: str
    user_id: str
    job_type: str
    status: str
    progress: int
    message: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class DocumentOut(BaseModel):
    id: str
    user_id: str
    owner_username: str | None = None
    owner_company_name: str | None = None
    project_id: str | None = None
    project_name: str | None = None
    selected_pages: list[int] = Field(default_factory=list)
    source_type: str = "pdf"
    original_name: str
    title: str
    content_hash: str
    file_size: int
    status: str
    created_at: datetime
    updated_at: datetime
    latest_job: JobOut | None = None
    duplicate_of: str | None = None
    # Hand-entered samples stored under a new name because the name was taken
    # in the project ({entered name: stored name}); only on the create response.
    renamed_samples: dict[str, str] = Field(default_factory=dict)


class ManualSampleIn(BaseModel):
    name: str
    # Template field key (pipeline/manual_input.FIELDS) -> number or text such as "<0,5".
    values: dict[str, float | str] = Field(default_factory=dict)


class ManualEntryIn(BaseModel):
    title: str
    project_id: str | None = None
    samples: list[ManualSampleIn]
    # Per name already used in the project: "new" stores it as "MV01 (2)",
    # "combine" adds the values to the existing sample.
    name_choices: dict[str, Literal["new", "combine"]] = Field(default_factory=dict)


class ProjectOut(BaseModel):
    id: str
    name: str
    company_id: str | None = None
    company_name: str | None = None
    owner_user_id: str
    created_by: str
    document_count: int = 0
    is_loose: bool = False
    # Whether the requesting account may delete it (database.may_delete_project).
    can_delete: bool = False
    created_at: datetime
    updated_at: datetime


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    document_id: str | None = None


class SampleGroupOut(BaseModel):
    id: str
    project_id: str
    project_name: str | None = None
    name: str
    created_by: str
    sample_count: int = 0
    created_at: datetime
    updated_at: datetime


class SampleGroupCreate(BaseModel):
    project_id: str
    name: str = Field(min_length=1, max_length=120)


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=180)
    project_id: str | None = None
    selected_pages: list[int] | None = None


class DocumentsProjectUpdate(BaseModel):
    document_ids: list[str]
    project_id: str | None = None


class ProcessDocumentRequest(BaseModel):
    project_id: str | None = None
    selected_pages: list[int] | None = None


class DocumentPageOut(BaseModel):
    document_id: str
    page_number: int
    classification: str
    text_preview: str
    width: float | None = None
    height: float | None = None
    is_selected: bool = False
    created_at: datetime
    updated_at: datetime


class CompanyThemeOut(BaseModel):
    company_name: str | None = None
    logo_url: str | None = None
    primary_color: str = "#236b38"
    secondary_color: str = "#174d2a"
    accent_color: str = "#ffb13d"


class CompanyOut(BaseModel):
    id: str
    name: str
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    notes: str | None = None
    logo_url: str | None = None
    primary_color: str
    secondary_color: str
    accent_color: str
    created_at: datetime
    updated_at: datetime
    account_count: int = 0
    document_count: int = 0
    kind: str = "organisation"


class AccountOut(BaseModel):
    id: str
    username: str | None = None
    email: str
    company_id: str
    company_name: str | None = None
    is_admin: bool = False
    status: str = "approved"
    created_at: datetime
    updated_at: datetime
    display_name: str | None = None
    org_role: str = "member"
    company_kind: str | None = None
    email_verification_required: bool = False
    email_verified_at: datetime | None = None
    status_updated_at: datetime | None = None
    contact_consent: bool | None = None


class RegisterRequest(BaseModel):
    display_name: str = Field(max_length=120)
    email: str = Field(max_length=254)
    password: str = Field(min_length=8, max_length=256)
    # "organisation" (a new one you own) or "invite" (join the organisation an
    # invite link belongs to). Personal workspaces can no longer be created.
    mode: str
    organisation_name: str | None = Field(default=None, max_length=160)
    invite_token: str | None = Field(default=None, max_length=200)
    accept_data_agreement: bool = False
    accept_contact: bool = False


class LocalLoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


class RegisterAccountOut(BaseModel):
    # "pending_approval": the account waits for an admin; "verify_email": a
    # confirmation link was sent as well. With verification on, an address that
    # already has an account gets the same answer, so sign-up can't be used to
    # probe. "active" (with a session) is no longer returned by sign-up.
    status: str
    email: str
    company_name: str
    session: LocalLoginOut | None = None


class InviteInfoOut(BaseModel):
    company_name: str
    company_logo_url: str | None = None
    expires_at: datetime


class EmailRequest(BaseModel):
    email: str = Field(max_length=254)


class TokenRequest(BaseModel):
    token: str = Field(max_length=200)


class PasswordResetRequest(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(min_length=8, max_length=256)


class OrganisationMemberOut(BaseModel):
    id: str
    username: str | None = None
    email: str
    display_name: str | None = None
    org_role: str
    status: str
    created_at: datetime


class OrganisationInviteOut(BaseModel):
    id: str
    created_at: datetime
    expires_at: datetime
    created_by_name: str | None = None


class OrganisationOut(BaseModel):
    id: str
    name: str
    kind: str
    logo_url: str | None = None
    my_role: str
    members: list[OrganisationMemberOut] = Field(default_factory=list)
    invites: list[OrganisationInviteOut] = Field(default_factory=list)


class OrganisationUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    # Turn a personal workspace into an organisation that can invite people.
    make_organisation: bool = False


class InviteCreatedOut(BaseModel):
    invite: OrganisationInviteOut
    # Shown once: only the token's hash is stored.
    url: str


class AgreementsOut(BaseModel):
    contact: bool = False
    data_version: str | None = None
    data_accepted_at: datetime | None = None


class ContactConsentUpdate(BaseModel):
    contact: bool


class AdminSettingsOut(BaseModel):
    email_verification_required: bool = False
    mail_configured: bool = False


class AdminSettingsUpdate(BaseModel):
    email_verification_required: bool


class AccountDeleteConfirm(BaseModel):
    # The account's email, typed by the admin, as a guard against a misclick.
    confirm_email: str


class CompanyRef(BaseModel):
    id: str
    name: str


class PendingAccountOut(BaseModel):
    id: str
    username: str | None = None
    email: str
    display_name: str | None = None
    company_id: str
    company_name: str | None = None
    company_logo_url: str | None = None
    status: str
    created_at: datetime
    status_updated_at: datetime | None = None
    # Set when the account joined through an invite; otherwise it created
    # company_name at sign-up and similar_companies may already be that client.
    invited_by: str | None = None
    new_organisation: bool = False
    similar_companies: list[CompanyRef] = []


class PendingApproval(BaseModel):
    # An existing organisation to add the account to instead of the one it
    # created at sign-up; omitted to approve the account where it is.
    company_id: str | None = Field(default=None, max_length=64)


class CompanyAccountCreate(BaseModel):
    company_name: str
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    notes: str | None = None
    logo_url: str | None = None
    primary_color: str = "#236b38"
    secondary_color: str = "#174d2a"
    accent_color: str = "#ffb13d"
    account_username: str | None = None
    account_email: str | None = None
    password: str = Field(min_length=8)


class CompanyUpdate(BaseModel):
    company_name: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    address: str | None = None
    notes: str | None = None
    logo_url: str | None = None
    primary_color: str | None = None
    secondary_color: str | None = None
    accent_color: str | None = None


class CompanyUserCreate(BaseModel):
    username: str
    email: str | None = None
    password: str = Field(min_length=8)


class AccountPasswordReset(BaseModel):
    password: str = Field(min_length=8)


class AdminOverviewOut(BaseModel):
    companies: list[CompanyOut] = Field(default_factory=list)
    accounts: list[AccountOut] = Field(default_factory=list)
    documents: list[DocumentOut] = Field(default_factory=list)


class AdminUploadAlertOut(BaseModel):
    document_id: str
    document_title: str
    original_name: str
    project_id: str | None = None
    project_name: str | None = None
    file_size: int
    document_status: str
    uploaded_at: datetime
    account_id: str
    account_username: str | None = None
    account_email: str | None = None
    company_id: str | None = None
    company_name: str | None = None
    company_logo_url: str | None = None
    is_read: bool = False
    job_id: str | None = None
    job_status: str | None = None
    job_progress: int | None = None
    job_message: str | None = None
    job_error: str | None = None
    run_id: str | None = None
    parser_route: str | None = None
    matcher_route: str | None = None
    run_duration_ms: int | None = None
    sample_count: int = 0
    raw_parameter_count: int = 0
    scored_parameter_count: int = 0


class UserActivityOut(BaseModel):
    id: int
    user_id: str
    account_username: str | None = None
    account_email: str | None = None
    company_id: str | None = None
    company_name: str | None = None
    event_type: str
    metadata: dict = Field(default_factory=dict)
    created_at: datetime


class EngagementPeriodOut(BaseModel):
    active_days: int = 0
    uploads: int = 0
    analyses: int = 0
    samples_analysed: int = 0
    reprocesses: int = 0
    merges: int = 0
    corrections: int = 0
    reports: int = 0
    projects: int = 0


class AccountEngagementOut(BaseModel):
    user_id: str
    username: str | None = None
    email: str | None = None
    company_id: str | None = None
    company_name: str | None = None
    first_active_at: datetime | None = None
    last_active_at: datetime | None = None
    current: EngagementPeriodOut
    previous: EngagementPeriodOut


class ClientActivityIn(BaseModel):
    event_type: str
    sample_count: int | None = Field(default=None, ge=0, le=100000)


class ProcessingRunEventOut(BaseModel):
    id: int
    run_id: str
    stage: str
    event_type: str
    label: str
    metadata: dict = Field(default_factory=dict)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None
    created_at: datetime


class ProcessingRunOut(BaseModel):
    id: str
    job_id: str
    document_id: str
    user_id: str
    status: str
    parser_route: str | None = None
    matcher_route: str | None = None
    summary: dict = Field(default_factory=dict)
    started_at: datetime
    finished_at: datetime | None = None
    duration_ms: int | None = None
    created_at: datetime
    updated_at: datetime
    document_title: str | None = None
    original_name: str | None = None
    file_size: int | None = None
    owner_username: str | None = None
    owner_company_name: str | None = None
    job_status: str | None = None
    job_progress: int | None = None
    job_message: str | None = None
    job_error: str | None = None


class ProcessingRunDetailOut(ProcessingRunOut):
    events: list[ProcessingRunEventOut] = Field(default_factory=list)
    document_runs: list[ProcessingRunOut] = Field(default_factory=list)


class LocalLoginRequest(BaseModel):
    username: str | None = None
    email: str | None = None
    password: str
    # Sent on a second attempt, after login answered that the current data
    # agreement has not been accepted yet.
    accept_data_agreement: bool | None = None
    accept_contact: bool | None = None


class SampleOut(BaseModel):
    id: str
    display_name: str
    document_count: int = 0
    document_titles: list[str] = Field(default_factory=list)
    project_id: str | None = None
    project_name: str | None = None
    sample_group_id: str | None = None
    sample_group_name: str | None = None
    projects: list[dict] = Field(default_factory=list)
    merge_status: str | None = None
    created_at: datetime
    updated_at: datetime


class SampleProjectUpdate(BaseModel):
    sample_ids: list[str] = Field(default_factory=list)
    project_id: str | None = None
    sample_group_id: str | None = None


class SampleUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=180)


class NormOverrideIn(BaseModel):
    """A user's own limits for one criterion (saved per user, see /api/norms)."""

    target: str
    parameter: str
    min: float | None = None            # None: no lower limit
    max: float | None = None            # None: no upper limit


class SavedNormsIn(BaseModel):
    """All of a user's norm changes; an empty list resets to the default norms."""

    overrides: list[NormOverrideIn] = Field(default_factory=list)


class SavedNormOut(BaseModel):
    target: str
    parameter: str
    unit: str | None = None
    min: float | None = None
    max: float | None = None
    default_min: float | None = None        # the stored norm now
    default_max: float | None = None
    saved_default_min: float | None = None  # the stored norm when the change was saved
    saved_default_max: float | None = None
    default_changed: bool = False           # the stored norm changed since
    stale: bool = False                     # the criterion no longer exists; not applied
    updated_at: datetime


class AnalysisRequest(BaseModel):
    sample_ids: list[str] = Field(default_factory=list)


class AnalysisDistanceRequest(BaseModel):
    sample_ids: list[str] = Field(default_factory=list)
    target: str


class CoverageOut(BaseModel):
    """How much of a target's criteria a score actually rests on.

    A score is normalised only over the criteria the sample has values for, so
    a fraction of 0.06 with a score of 1.0 means one criterion out of sixteen
    was measured, and it passed. Show this next to the score.
    """

    fraction: float
    criteria_present: int
    criteria_total: int


class FlagOut(BaseModel):
    """A per-sample indicator shown next to the target scores, not part of them
    (e.g. "Zandafscheiding haalbaar": Zandgehalte >= 50 % ds)."""

    parameter: str
    value: float | None = None
    unit: str | None = None
    min: float | None = None
    max: float | None = None
    passed: bool | None = None   # None: the sample has no value for it


class CriterionOut(BaseModel):
    """One weighted criterion behind a target score, for display only: the
    score itself comes from run_cbc. See TRANSPARENCY_API_CONTRACT.md."""

    parameter: str
    value: float | None = None          # None: the sample has no value for it
    unit: str | None = None
    weight: float
    min: float | None = None            # None: no lower limit
    max: float | None = None            # None: no upper limit
    passed: int = -1                    # 1 pass, 0 fail, -1 no value or no limits
    spec_type: str | None = None        # range | min_only | max_only | none
    distance_pct: float | list[float | None] | None = None   # a pair for ranges
    distance_abs: float | list[float | None] | None = None
    basis: str | None = None
    norm_text: str | None = None
    source: str | None = None
    status: str | None = None
    weight_status: str | None = None
    # Set when the user's saved norms change this criterion's limits; min/max
    # are then the user's limits and these the rules database's.
    norm_overridden: bool = False
    default_min: float | None = None
    default_max: float | None = None
    corrected: bool = False             # the value is a user's correction


class GrainSizeOut(BaseModel):
    """Whether a sample has a complete grain-size distribution (lutum, silt
    and sand). Monitoring only; see backend/app/services/grain_size.py."""

    complete: bool
    found: list[str] = Field(default_factory=list)   # lutum | silt | zand


class PlausibilityOut(BaseModel):
    """A value that cannot be right as reported. Flagged, never changed, and
    still scored; see pipeline/plausibility.py."""

    parameter: str
    value: float
    rule: str                           # below_min | above_max | exceeds
    limit: float
    related: str | None = None          # the parameter an "exceeds" rule compares against
    related_value: float | None = None


class SampleAnalysisOut(BaseModel):
    sample_id: str
    display_name: str
    scores: dict[str, float]
    coverage: dict[str, CoverageOut] = Field(default_factory=dict)
    flags: dict[str, FlagOut] = Field(default_factory=dict)
    criteria: dict[str, list[CriterionOut]] = Field(default_factory=dict)
    grain_size: GrainSizeOut | None = None
    plausibility: list[PlausibilityOut] = Field(default_factory=list)


class DistanceFeatureOut(BaseModel):
    feature: str
    status: str
    direction: str | None = None
    count: int
    distance_pct: float
    abs_distance_pct: float | None = None


class AnalysisDistanceOut(BaseModel):
    target: str
    order: list[str] = Field(default_factory=list)
    features: list[DistanceFeatureOut] = Field(default_factory=list)


class ProvenanceMergeOut(BaseModel):
    """For a merged sample: how this value relates to the other lab report."""

    resolution: str                     # wbo | averaged | supplement
    other_value: str | None = None      # the other report's value, as reported
    other_unit: str | None = None


class ProvenanceOut(BaseModel):
    """How a scored value was produced, from the matcher's diagnostic row.
    Monitoring only; see TRANSPARENCY_API_CONTRACT.md."""

    original_parameter: str | None = None   # the lab's row label
    original_value: str | None = None
    original_unit: str | None = None
    status: str | None = None
    conversion_source: str | None = None    # alias | ai | ...
    calculation_detail: str | None = None
    confidence: float | None = None
    source_document_id: str | None = None
    source_document_title: str | None = None
    merge: ProvenanceMergeOut | None = None


class CorrectionIn(BaseModel):
    """A value a user corrects (or adds) for one canonical parameter."""

    parameter: str
    value: float
    note: str | None = None


class CorrectionOut(BaseModel):
    """A corrected value. It is applied every time the sample is scored, so it
    survives reprocessing until removed; values derived from it follow it."""

    sample_id: str
    parameter: str
    value: float
    original_value: float | None = None   # what the report produced; None: the report had none
    unit: str | None = None
    note: str | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime


class ScoredParameterOut(BaseModel):
    sample_id: str
    display_name: str
    document_id: str
    document_title: str | None = None
    parameter: str
    value: float | None = None
    unit: str | None = None
    updated_at: datetime
    provenance: ProvenanceOut | None = None
    correction: CorrectionOut | None = None


class RawParameterOut(BaseModel):
    sample_id: str
    display_name: str
    document_id: str
    document_title: str | None = None
    parameter: str
    value: str | None = None
    unit: str | None = None
    created_at: datetime


class SampleParameterDataOut(BaseModel):
    sample_id: str
    display_name: str
    document_titles: list[str] = Field(default_factory=list)
    scored_parameters: list[ScoredParameterOut] = Field(default_factory=list)
    raw_parameters: list[RawParameterOut] = Field(default_factory=list)


class AnalysisDataOut(BaseModel):
    samples: list[SampleParameterDataOut]
    parameters: list[str] = Field(default_factory=list)
    raw_count: int = 0
    scored_count: int = 0


class AnalysisOut(BaseModel):
    samples: list[SampleAnalysisOut]
    targets: list[str] = Field(default_factory=list)


class AICheckOut(BaseModel):
    """Gemini's advice for the admin (services/ai_checks.py). Never used in results."""
    id: str
    kind: str
    document_id: str | None = None
    run_id: str | None = None
    reasons: list[str] = Field(default_factory=list)
    status: str
    model: str | None = None
    calls: int = 0
    summary: dict = Field(default_factory=dict)
    narrative: str | None = None
    error: str | None = None
    reviewed_by: str | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    finished_at: datetime | None = None
    document_title: str | None = None
    original_name: str | None = None


class AIHealthOut(BaseModel):
    enabled: bool
    key_present: bool
    reachable: bool
    models: dict = Field(default_factory=dict)
    models_missing: list[str] = Field(default_factory=list)
    error: str | None = None
    checked_seconds_ago: int = 0
    calls_last_24h: int = 0
    daily_call_budget: int = 0
    spot_check_docs: int = 0
    spot_check_hour: int = 0
    last_report_at: datetime | None = None


class PairSideIn(BaseModel):
    document_id: str
    sample_id: str


class PairChoiceIn(BaseModel):
    """'pair' merges the two samples, 'separate' keeps them apart, 'auto'
    leaves it to the automatic matching again."""
    wbo: PairSideIn
    supplement: PairSideIn
    choice: str = Field(pattern="^(pair|separate|auto)$")


class PairSideOut(BaseModel):
    document_id: str
    document_title: str
    sample_id: str
    name: str


class PairingOut(BaseModel):
    sample_id: str
    name: str
    manual: bool
    wbo: PairSideOut
    supplement: PairSideOut


class PairCandidateOut(BaseModel):
    wbo: PairSideOut
    supplement: PairSideOut


class PairConflictOut(BaseModel):
    candidates: list[PairCandidateOut]


class PairingOverviewOut(BaseModel):
    pairings: list[PairingOut]
    conflicts: list[PairConflictOut]
    unpaired_wbo: list[PairSideOut]
    unpaired_supplements: list[PairSideOut]
