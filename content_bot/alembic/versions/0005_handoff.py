"""integration: handoff outbox, assets, delivery records

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:

    op.create_table('handoffs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('content_id', sa.Integer(), nullable=False),
    sa.Column('revision_id', sa.Integer(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=80), nullable=False),
    sa.Column('payload_json', sa.Text(), nullable=False),
    sa.Column('targets_json', sa.Text(), nullable=False),
    sa.Column('due_at', sa.Text(), nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('sender_job_id', sa.String(length=64), nullable=True),
    sa.Column('sender_state', sa.String(length=24), nullable=True),
    sa.Column('finalized', sa.Boolean(), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_attempt_at', sa.Text(), nullable=True),
    sa.Column('last_error', sa.String(length=64), nullable=True),
    sa.Column('cancel_requested_at', sa.Text(), nullable=True),
    sa.Column('cancel_synced_at', sa.Text(), nullable=True),
    sa.Column('revoked_pending_json', sa.Text(), nullable=False),
    sa.Column('accepted_at', sa.Text(), nullable=True),
    sa.Column('last_polled_at', sa.Text(), nullable=True),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['contents.id'], ),
    sa.ForeignKeyConstraint(['revision_id'], ['content_revisions.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('idempotency_key')
    )
    with op.batch_alter_table('handoffs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_handoffs_content_id'), ['content_id'], unique=False)
        batch_op.create_index('ix_handoffs_state_next', ['state', 'next_attempt_at'], unique=False)

    op.create_table('delivery_records',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('handoff_id', sa.Integer(), nullable=False),
    sa.Column('destination_id', sa.Integer(), nullable=False),
    sa.Column('chat_id', sa.BigInteger(), nullable=False),
    sa.Column('state', sa.String(length=24), nullable=False),
    sa.Column('message_ids_json', sa.Text(), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('error_code', sa.String(length=64), nullable=True),
    sa.Column('sent_at', sa.Text(), nullable=True),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['destination_id'], ['destinations.id'], ),
    sa.ForeignKeyConstraint(['handoff_id'], ['handoffs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('delivery_records', schema=None) as batch_op:
        batch_op.create_index('ix_delivery_handoff_chat', ['handoff_id', 'chat_id'], unique=True)

    op.create_table('handoff_assets',
    sa.Column('handoff_id', sa.Integer(), nullable=False),
    sa.Column('item_key', sa.String(length=16), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=False),
    sa.Column('sender_asset_id', sa.String(length=64), nullable=False),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['handoff_id'], ['handoffs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('handoff_id', 'item_key')
    )



def downgrade() -> None:

    op.drop_table('handoff_assets')
    with op.batch_alter_table('delivery_records', schema=None) as batch_op:
        batch_op.drop_index('ix_delivery_handoff_chat')

    op.drop_table('delivery_records')
    with op.batch_alter_table('handoffs', schema=None) as batch_op:
        batch_op.drop_index('ix_handoffs_state_next')
        batch_op.drop_index(batch_op.f('ix_handoffs_content_id'))

    op.drop_table('handoffs')

