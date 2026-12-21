"""initial schema"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def pk() -> sa.Column:
    return sa.Column("id", sa.Uuid, primary_key=True)


def request_fk() -> sa.Column:
    return sa.Column(
        "request_id",
        sa.Uuid,
        sa.ForeignKey("intake_request.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "user_account",
        pk(),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("session_version", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("email", name="uq_user_email"),
        sa.CheckConstraint("role IN ('CLIENT', 'REVIEWER', 'ADMIN')", name="ck_user_role"),
    )
    op.create_table(
        "category",
        pk(),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("name", name="uq_category_name"),
    )
    op.create_table(
        "intake_request",
        pk(),
        sa.Column("client_id", sa.Uuid, sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("reviewer_id", sa.Uuid, sa.ForeignKey("user_account.id")),
        sa.Column(
            "category_id",
            sa.Uuid,
            sa.ForeignKey("category.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'IN_REVIEW', 'CHANGES_REQUESTED', "
            "'COMPLETED', 'REJECTED')",
            name="ck_request_status",
        ),
        sa.CheckConstraint(
            "status NOT IN ('IN_REVIEW', 'CHANGES_REQUESTED') OR reviewer_id IS NOT NULL",
            name="ck_request_reviewer",
        ),
    )
    op.create_index("ix_request_client", "intake_request", ["client_id", "updated_at", "id"])
    op.create_index(
        "ix_request_reviewer", "intake_request", ["reviewer_id", "status", "updated_at"]
    )
    op.create_index("ix_request_category", "intake_request", ["category_id"])
    op.create_index("ix_request_status", "intake_request", ["status", "updated_at"])
    op.create_table(
        "review_comment",
        pk(),
        request_fk(),
        sa.Column("author_id", sa.Uuid, sa.ForeignKey("user_account.id"), nullable=False),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("internal", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_comment_request", "review_comment", ["request_id", "created_at", "id"])
    op.create_table(
        "audit_event",
        pk(),
        sa.Column("actor_id", sa.Uuid),
        sa.Column("target_id", sa.Uuid, nullable=False),
        sa.Column("action", sa.String(80), nullable=False),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_audit_target", "audit_event", ["target_id", "created_at"])
    op.create_table(
        "attachment",
        pk(),
        request_fk(),
        sa.Column("filename", sa.String(150), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("content", sa.LargeBinary, nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.CheckConstraint(
            "size BETWEEN 1 AND 5242880 AND size = length(content)", name="ck_attachment_size"
        ),
    )
    op.create_index("ix_attachment_request", "attachment", ["request_id"])


def downgrade() -> None:
    for table in (
        "attachment",
        "audit_event",
        "review_comment",
        "intake_request",
        "category",
        "user_account",
    ):
        op.drop_table(table)
