"""Add versioned in-conversation memory state.

Revision ID: 20261202_0010
Revises: 20261013_0009
Create Date: 2026-12-02
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261202_0010"
down_revision: str | None = "20261013_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OWNER_NAMES = ("tenant_id", "principal_id", "mode", "store_id")
JSON_VALUE = sa.JSON(none_as_null=True).with_variant(
    postgresql.JSONB(none_as_null=True), "postgresql"
)


def upgrade() -> None:
    op.create_table(
        "v2_conversation_state",
        sa.Column("conversation_id", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.String(length=160), nullable=False),
        sa.Column("principal_id", sa.String(length=160), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("store_id", sa.String(length=64), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("state_json", JSON_VALUE, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("revision >= 1", name="ck_v2_conversation_state_revision"),
        sa.ForeignKeyConstraint(
            ["conversation_id", *OWNER_NAMES],
            ["v2_conversations.id", *[f"v2_conversations.{c}" for c in OWNER_NAMES]],
            name="fk_v2_conversation_state_owner",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("conversation_id"),
    )
    op.create_index(
        "ix_v2_conversation_state_expires_at",
        "v2_conversation_state",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_v2_conversation_state_expires_at", table_name="v2_conversation_state"
    )
    op.drop_table("v2_conversation_state")
