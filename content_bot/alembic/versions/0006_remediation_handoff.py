"""remediation: frozen handoff request, release boundary, cancel reason, durable admin alerts

Revision ID: 0006
Revises: 0005
"""
import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('contents', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cancel_reason', sa.String(length=32), nullable=True))
    with op.batch_alter_table('handoffs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('request_json', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('request_fingerprint', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('request_frozen_at', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('first_post_at', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('released_at', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('cancelled_by', sa.BigInteger(), nullable=True))
    op.create_table('admin_alerts',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('dedupe_key', sa.String(length=128), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('content_id', sa.Integer(), nullable=True),
    sa.Column('details_json', sa.Text(), nullable=False),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('delivered_at', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('dedupe_key')
    )


def downgrade() -> None:
    op.drop_table('admin_alerts')
    with op.batch_alter_table('handoffs', schema=None) as batch_op:
        for col in ('cancelled_by', 'released_at', 'first_post_at', 'request_frozen_at', 'request_fingerprint',
                    'request_json'):
            batch_op.drop_column(col)
    with op.batch_alter_table('contents', schema=None) as batch_op:
        batch_op.drop_column('cancel_reason')
