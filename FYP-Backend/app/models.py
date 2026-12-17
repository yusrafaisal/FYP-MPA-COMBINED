"""The database tables (8). A simplified version of SDS section 5.

Big documents (a rule record, a parsed chart, a full evaluation result) are kept whole in JSON columns,
as the SDS does with JSONB: they are always read and written as one piece.
"""
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    username: Mapped[str] = mapped_column(String, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)                 # clinic_staff | kb_reviewer | admin
    password_hash: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserSession(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String, primary_key=True)    # random token, sent as the cookie
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    """Insert only. Each row stores the hash of the row before it, so a changed or removed row is detected."""
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[str] = mapped_column(String)               # "2026-12-15T10:15:00Z" (kept as text so the hash never changes)
    actor: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    target: Mapped[str] = mapped_column(String)
    prev_hash: Mapped[str] = mapped_column(String)
    hash: Mapped[str] = mapped_column(String)


class RuleRecord(Base):
    __tablename__ = "rule_records"
    record_id: Mapped[str] = mapped_column(String, primary_key=True)      # e.g. cimzia__uhc__commercial
    drug: Mapped[str] = mapped_column(String)
    requested_ingredient: Mapped[str | None] = mapped_column(String, nullable=True)
    payer: Mapped[str] = mapped_column(String)
    plan_type: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, default="draft")          # draft | active
    approved_by: Mapped[str | None] = mapped_column(String, nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    original_json: Mapped[dict] = mapped_column(JSON)      # Phase 1 rule record, as generated
    sorted_json: Mapped[dict] = mapped_column(JSON)        # Sakina's sorted record (what the matcher reads)
    sorted_sha256: Mapped[str] = mapped_column(String)
    detail_json: Mapped[dict] = mapped_column(JSON)        # RuleRecordDetail shape for the UI (api.md)
    pdf_path: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # Versions (step 8). base_id = drug__payer__plan. Version 1 comes from the repos; an upload adds v2, v3 ...
    # (record_id base__v2). Patient checks use the ONE version with in_use = True; an upload is used only after approval.
    base_id: Mapped[str | None] = mapped_column(String, nullable=True, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    in_use: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String, default="repo")             # repo | upload
    run_id: Mapped[str | None] = mapped_column(String, nullable=True)       # the upload run that made it
    approved_into: Mapped[str | None] = mapped_column(String, nullable=True)


class ReviewItem(Base):
    __tablename__ = "review_items"
    item_id: Mapped[str] = mapped_column(String, primary_key=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("rule_records.record_id"), index=True)
    criterion_key: Mapped[str] = mapped_column(String)
    item_json: Mapped[dict] = mapped_column(JSON)          # ReviewItem shape for the UI, without status/decision
    status: Mapped[str] = mapped_column(String, default="open")           # open | decided
    decision: Mapped[str | None] = mapped_column(String, nullable=True)   # approve | correct | reject
    corrected_check: Mapped[str | None] = mapped_column(String, nullable=True)
    corrected_params: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewer: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Patient(Base):
    __tablename__ = "patients"
    patient_id: Mapped[str] = mapped_column(String, primary_key=True)
    summary_json: Mapped[dict] = mapped_column(JSON)       # PatientSummary shape for the UI (api.md), without last_evaluation
    record_id: Mapped[str | None] = mapped_column(ForeignKey("rule_records.record_id"), nullable=True)
    source_file: Mapped[str] = mapped_column(String)
    chart_json: Mapped[dict] = mapped_column(JSON)         # chart in Sakina's format (contracts/chart_format.md)
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Evaluation(Base):
    """Never changed after it is written. A re-run makes a new row (SDS FR-CM-08)."""
    __tablename__ = "evaluations"
    evaluation_id: Mapped[str] = mapped_column(String, primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("rule_records.record_id"))
    therapy_phase: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[str] = mapped_column(String)
    root_result: Mapped[str] = mapped_column(String)
    root_result_if_attested: Mapped[str] = mapped_column(String)
    decision: Mapped[str] = mapped_column(String)
    result_json: Mapped[dict] = mapped_column(JSON)        # the whole matcher result (C4)


class Run(Base):
    """One policy upload and its Phase 1 run (POST /policies). The UI polls GET /runs/{id}."""
    __tablename__ = "runs"
    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    status: Mapped[str] = mapped_column(String, default="queued")   # queued | running | done | failed
    progress: Mapped[int] = mapped_column(Integer, default=0)
    step: Mapped[str] = mapped_column(String, default="Queued")
    record_id: Mapped[str | None] = mapped_column(String, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    filename: Mapped[str] = mapped_column(String)
    payer: Mapped[str] = mapped_column(String)
    drug: Mapped[str] = mapped_column(String)
    pdf_path: Mapped[str] = mapped_column(String)
    started_by: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    mode: Mapped[str | None] = mapped_column(String, nullable=True)         # replay | openai
    cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)    # what the OpenAI calls cost (0 in replay)
    log: Mapped[str | None] = mapped_column(Text, nullable=True)            # Phase 1's own log lines, for checking a run


class ChartFile(Base):
    """Every chart file the folder loader has looked at, so a restart only reads new or changed files.
    outcome: patient | no_drug | no_diagnosis | unreadable"""
    __tablename__ = "chart_files"
    source: Mapped[str] = mapped_column(String, primary_key=True)        # path inside PATIENTS_DIR
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    outcome: Mapped[str] = mapped_column(String)
    patient_id: Mapped[str | None] = mapped_column(String, nullable=True)


class PaRequest(Base):
    """A PA request made by an admin (Zara) for one patient, one drug and one payer. Clinic staff (Ayesha) check the chart.
    Whether a rule record exists for the drug + payer is NOT stored: it is worked out each time, so a request
    becomes checkable by itself once a KB reviewer approves a matching record."""
    __tablename__ = "pa_requests"
    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    drug: Mapped[str] = mapped_column(String)               # as typed or picked by the admin
    payer: Mapped[str] = mapped_column(String)              # one of the five payer names (extraction.PAYER_NAMES)
    created_by: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReviewChat(Base):
    """One message in the chat a KB reviewer has with the AI about ONE review item (the conversational "Correct").
    role is "user" (the reviewer) or "assistant" (the AI). An assistant message that proposes a fix carries it in `proposal`;
    `state` is then open | applied | superseded. Saved so the conversation is there when the reviewer comes back."""
    __tablename__ = "review_chat"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    item_id: Mapped[str] = mapped_column(ForeignKey("review_items.item_id"), index=True)
    role: Mapped[str] = mapped_column(String)
    author: Mapped[str] = mapped_column(String)             # username for the reviewer, "AI" for the assistant
    text: Mapped[str] = mapped_column(Text)
    proposal: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    state: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
