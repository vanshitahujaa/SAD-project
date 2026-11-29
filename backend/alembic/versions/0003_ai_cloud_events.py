"""Event types for AI assistant prompts and cloud API calls."""
from alembic import op

revision = "0003_ai_cloud_events"
down_revision = "0002_live_demo"
branch_labels = None
depends_on = None


def upgrade():
    # SQLAlchemy stores enum member names. Fresh installs already have these
    # values from 0001's create_all, so the additions must be idempotent.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'AI_PROMPT'")
        op.execute("ALTER TYPE eventtype ADD VALUE IF NOT EXISTS 'CLOUD_API_CALL'")


def downgrade():
    # PostgreSQL cannot drop enum values; unused values are harmless.
    pass
