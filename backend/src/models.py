from sqlalchemy import (
    JSON, BigInteger, Boolean, Column, ForeignKey, Index, Integer, MetaData,
    PrimaryKeyConstraint, String, Table, Text,
)


metadata = MetaData()
users = Table(
    "users", metadata,
    Column("email", String(160), primary_key=True),
    Column("role", String(16), nullable=False),
    Column("password_hash", String(256), nullable=False),
)
inputs = Table(
    "input_batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("label", String(100), nullable=False),
    Column("owner", String(160), ForeignKey("users.email"), nullable=False),
    Column("checksum", String(64), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("is_demo", Boolean, nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
)
runs = Table(
    "runs", metadata,
    Column("id", String(36), primary_key=True),
    Column("input_id", String(36), ForeignKey("input_batches.id"), nullable=False),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("status", String(16), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("finished_at_ms", BigInteger),
    Column("attempts", Integer, nullable=False),
    Column("claim", String(36)),
    Column("lease_at_ms", BigInteger),
    Column("error", Text),
    Index("runs_claim_order", "status", "created_at_ms"),
)
results = Table(
    "run_evidence", metadata,
    Column("run_id", String(36), ForeignKey("runs.id"), primary_key=True),
    Column("checksum", String(64), nullable=False),
    Column("evidence", JSON, nullable=False),
)
audits = Table(
    "audit_events", metadata,
    Column("id", String(36), primary_key=True),
    Column("actor", String(160), ForeignKey("users.email"), nullable=False),
    Column("action", String(24), nullable=False),
    Column("subject", String(36), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("audit_created", "created_at_ms"),
)
weighing_batches = Table(
    "weighing_batches", metadata,
    Column("id", String(36), primary_key=True),
    Column("code", String(24), nullable=False, unique=True),
    Column("owner", String(160), ForeignKey("users.email"), nullable=False),
    Column("minimum_loss_per_mille", Integer, nullable=False),
    Column("maximum_loss_per_mille", Integer, nullable=False),
    Column("trays", JSON, nullable=False),
    Column("status", String(8), nullable=False),
    Column("run_id", String(36), ForeignKey("runs.id")),
    Column("created_at_ms", BigInteger, nullable=False),
    Column("sealed_at_ms", BigInteger),
)
scale_tickets = Table(
    "scale_tickets", metadata,
    Column("receipt_id", String(36), primary_key=True),
    Column("scale", String(8), nullable=False),
    Column("ticket_no", String(24), nullable=False),
    Column("batch_id", String(36), ForeignKey("weighing_batches.id"), nullable=False),
    Column("tray", String(24), nullable=False),
    Column("grams", Integer, nullable=False),
    Column("disposition", String(8), nullable=False),
    Column("created_at_ms", BigInteger, nullable=False),
    Index("scale_ticket_number", "scale", "ticket_no", unique=True),
)
batch_slots = Table(
    "batch_slots", metadata,
    Column("batch_id", String(36), ForeignKey("weighing_batches.id"), nullable=False),
    Column("tray", String(24), nullable=False),
    Column("scale", String(8), nullable=False),
    Column("receipt_id", String(36), ForeignKey("scale_tickets.receipt_id"), nullable=False),
    PrimaryKeyConstraint("batch_id", "tray", "scale"),
)
