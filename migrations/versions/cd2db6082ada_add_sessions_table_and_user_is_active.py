"""add_sessions_table_and_user_is_active

Revision ID: cd2db6082ada
Revises: ae67a5c0bd9b
Create Date: 2026-12-05

Adds:
- `users.is_active` boolean (default TRUE) so accounts can be disabled without
  a schema change.
- `sessions` table — opaque-token server-side sessions keyed by SHA-256 of
  the raw token. See ADR-008.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'cd2db6082ada'
down_revision: Union[str, Sequence[str], None] = 'ae67a5c0bd9b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # users.is_active — server default TRUE so existing rows backfill cleanly.
    op.add_column(
        'users',
        sa.Column(
            'is_active',
            sa.Boolean(),
            server_default=sa.text('TRUE'),
            nullable=False,
        ),
    )

    op.create_table(
        'sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        # SHA-256 hex of the raw cookie token. 64 chars. We never store the
        # raw token — a DB compromise shouldn't yield usable session cookies.
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        # Set when the user (or the system) explicitly logs out / revokes.
        # Separate from expiry so we can tell a cleanup job what to prune.
        sa.Column('revoked_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_sessions_token_hash'),
    )
    # Hot path: look up a session by its token_hash on every authed request.
    # The UNIQUE constraint already creates an index; nothing extra needed.
    # Secondary path: list a user's active sessions (future "sessions" UI).
    op.create_index(
        'ix_sessions_user_created',
        'sessions',
        ['user_id', sa.literal_column('created_at DESC')],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_sessions_user_created', table_name='sessions')
    op.drop_table('sessions')
    op.drop_column('users', 'is_active')
