"""remediation: durable album assembly (collections + components)

Revision ID: 0007
Revises: 0006
"""
import sqlalchemy as sa
from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('album_collections',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('chat_id', sa.BigInteger(), nullable=False),
    sa.Column('media_group_id', sa.String(length=64), nullable=False),
    sa.Column('author_id', sa.Integer(), nullable=False),
    sa.Column('author_telegram_id', sa.BigInteger(), nullable=False),
    sa.Column('target_content_id', sa.Integer(), nullable=True),
    sa.Column('state', sa.String(length=16), nullable=False),
    sa.Column('generation', sa.Integer(), nullable=False),
    sa.Column('built_generation', sa.Integer(), nullable=False),
    sa.Column('content_id', sa.Integer(), nullable=True),
    sa.Column('revision_id', sa.Integer(), nullable=True),
    sa.Column('last_received_at', sa.Text(), nullable=False),
    sa.Column('error', sa.String(length=64), nullable=True),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['author_id'], ['content_admins.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('chat_id', 'media_group_id', name='uq_album_chat_group')
    )
    op.create_table('album_components',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('collection_id', sa.Integer(), nullable=False),
    sa.Column('message_id', sa.BigInteger(), nullable=False),
    sa.Column('item_json', sa.Text(), nullable=False),
    sa.Column('download_state', sa.String(length=16), nullable=False),
    sa.Column('download_attempts', sa.Integer(), nullable=False),
    sa.Column('local_name', sa.String(length=64), nullable=True),
    sa.Column('sha256', sa.String(length=64), nullable=True),
    sa.Column('size', sa.BigInteger(), nullable=True),
    sa.Column('late', sa.Boolean(), nullable=False),
    sa.Column('late_notified', sa.Boolean(), nullable=False),
    sa.Column('received_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['collection_id'], ['album_collections.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('collection_id', 'message_id', name='uq_album_component_message')
    )
    with op.batch_alter_table('album_components', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_album_components_collection_id'), ['collection_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('album_components', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_album_components_collection_id'))
    op.drop_table('album_components')
    op.drop_table('album_collections')
