"""Onboarding uploads (live mode part 2).

A confirmed sales-history file waits in onboarding_uploads for its import job
(onboarding.import_sales); the file is deleted when the job finishes and the
report stays. Suppliers and products are imported inside the request.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-28 20:27:38.358882

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '0009'
down_revision: Union[str, None] = '0008'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('onboarding_uploads',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('filename', sa.String(length=255), nullable=True),
    sa.Column('content', sa.LargeBinary(), nullable=True),
    sa.Column('options', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='PENDING', nullable=False),
    sa.Column('report', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('job_id', sa.Integer(), nullable=True),
    sa.Column('created_by', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("kind IN ('suppliers', 'products', 'sales')", name=op.f('ck_onboarding_uploads_kind_valid')),
    sa.CheckConstraint("status IN ('PENDING', 'IMPORTED', 'FAILED')", name=op.f('ck_onboarding_uploads_status_valid')),
    sa.ForeignKeyConstraint(['created_by'], ['users.id'], name=op.f('fk_onboarding_uploads_created_by_users'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['job_id'], ['job_runs.id'], name=op.f('fk_onboarding_uploads_job_id_job_runs'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_onboarding_uploads'))
    )


def downgrade() -> None:
    op.drop_table('onboarding_uploads')
