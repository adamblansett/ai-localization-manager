"""Add SHA-256 hash chain columns to audit_events.

Revision ID: 0002_audit_hash_chain
Revises: 0001_initial_schema
Create Date: 2026-12-27 22:35:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_audit_hash_chain"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_GENESIS_HASH = "0" * 64


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column("chain_index", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "audit_events",
        sa.Column(
            "previous_hash",
            sa.String(length=64),
            nullable=False,
            server_default=_GENESIS_HASH,
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column("entry_hash", sa.String(length=64), nullable=False, server_default=""),
    )
    op.create_index(
        op.f("ix_audit_events_chain_index"),
        "audit_events",
        ["chain_index"],
        unique=False,
    )
    op.create_index(
        op.f("ix_audit_events_entry_hash"),
        "audit_events",
        ["entry_hash"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_audit_events_entry_hash"), table_name="audit_events")
    op.drop_index(op.f("ix_audit_events_chain_index"), table_name="audit_events")
    with op.batch_alter_table("audit_events") as batch_op:
        batch_op.drop_column("entry_hash")
        batch_op.drop_column("previous_hash")
        batch_op.drop_column("chain_index")
