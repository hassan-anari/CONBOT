"""content workflow: contents, revisions, review messages

Revision ID: 0004
Revises: 0003
"""
import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:

    op.create_table('contents',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=False),
    sa.Column('author_telegram_id', sa.BigInteger(), nullable=False),
    sa.Column('mode', sa.String(length=24), nullable=False),
    sa.Column('status', sa.String(length=24), nullable=False),
    sa.Column('author_visible_status', sa.String(length=24), nullable=True),
    sa.Column('current_revision_id', sa.Integer(), nullable=True),
    sa.Column('due_override_kind', sa.String(length=16), nullable=True),
    sa.Column('due_override_at', sa.Text(), nullable=True),
    sa.Column('approved_at', sa.Text(), nullable=True),
    sa.Column('cancelled_at', sa.Text(), nullable=True),
    sa.Column('cancelled_by', sa.BigInteger(), nullable=True),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['author_id'], ['content_admins.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('contents', schema=None) as batch_op:
        batch_op.create_index('ix_contents_author_status', ['author_id', 'status'], unique=False)

    op.create_table('content_revisions',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('content_id', sa.Integer(), nullable=False),
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('original_payload_json', sa.Text(), nullable=False),
    sa.Column('final_payload_json', sa.Text(), nullable=True),
    sa.Column('pack_id', sa.Integer(), nullable=True),
    sa.Column('conversion', sa.String(length=16), nullable=True),
    sa.Column('schedule_kind', sa.String(length=16), nullable=True),
    sa.Column('requested_due_at', sa.Text(), nullable=True),
    sa.Column('target_snapshot_json', sa.Text(), nullable=True),
    sa.Column('source_chat_id', sa.BigInteger(), nullable=False),
    sa.Column('source_message_ids_json', sa.Text(), nullable=False),
    sa.Column('preview_chat_id', sa.BigInteger(), nullable=True),
    sa.Column('preview_message_ids_json', sa.Text(), nullable=False),
    sa.Column('submitted_at', sa.Text(), nullable=True),
    sa.Column('decided_by', sa.BigInteger(), nullable=True),
    sa.Column('decided_at', sa.Text(), nullable=True),
    sa.Column('reject_reason', sa.Text(), nullable=True),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['content_id'], ['contents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['pack_id'], ['emoji_packs.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('content_revisions', schema=None) as batch_op:
        batch_op.create_index('ix_revisions_content_number', ['content_id', 'number'], unique=True)

    op.create_table('review_messages',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('revision_id', sa.Integer(), nullable=False),
    sa.Column('admin_telegram_id', sa.BigInteger(), nullable=False),
    sa.Column('chat_id', sa.BigInteger(), nullable=False),
    sa.Column('preview_message_ids_json', sa.Text(), nullable=False),
    sa.Column('card_message_id', sa.BigInteger(), nullable=True),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['revision_id'], ['content_revisions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('review_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_review_messages_revision_id'), ['revision_id'], unique=False)




def downgrade() -> None:

    with op.batch_alter_table('review_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_review_messages_revision_id'))

    op.drop_table('review_messages')
    with op.batch_alter_table('content_revisions', schema=None) as batch_op:
        batch_op.drop_index('ix_revisions_content_number')

    op.drop_table('content_revisions')
    with op.batch_alter_table('contents', schema=None) as batch_op:
        batch_op.drop_index('ix_contents_author_status')

    op.drop_table('contents')

