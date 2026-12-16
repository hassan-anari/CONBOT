"""emoji packs, builder and ui pack

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:

    op.create_table('emoji_packs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('short_name', sa.String(length=64), nullable=False),
    sa.Column('title', sa.String(length=128), nullable=False),
    sa.Column('label', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('origin', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('is_default', sa.Boolean(), nullable=False),
    sa.Column('emoji_count', sa.Integer(), nullable=False),
    sa.Column('registered_by', sa.BigInteger(), nullable=False),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('short_name')
    )
    op.create_table('ui_pack_cache',
    sa.Column('short_name', sa.String(length=64), nullable=False),
    sa.Column('mapping_json', sa.Text(), nullable=False),
    sa.Column('fetched_at', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('short_name')
    )
    op.create_table('ui_pack_setting',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('short_name', sa.String(length=64), nullable=True),
    sa.Column('mapping_json', sa.Text(), nullable=False),
    sa.Column('updated_by', sa.BigInteger(), nullable=True),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('pack_builds',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('actor_telegram_id', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('source_pack_ids_json', sa.Text(), nullable=False),
    sa.Column('selected_json', sa.Text(), nullable=False),
    sa.Column('resolutions_json', sa.Text(), nullable=False),
    sa.Column('title', sa.String(length=64), nullable=True),
    sa.Column('short_name', sa.String(length=64), nullable=True),
    sa.Column('created_set', sa.Boolean(), nullable=False),
    sa.Column('added_count', sa.Integer(), nullable=False),
    sa.Column('result_pack_id', sa.Integer(), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('last_error', sa.String(length=128), nullable=True),
    sa.Column('created_at', sa.Text(), nullable=False),
    sa.Column('updated_at', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['result_pack_id'], ['emoji_packs.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('pack_emojis',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('pack_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('custom_emoji_id', sa.String(length=32), nullable=False),
    sa.Column('emoji', sa.String(length=32), nullable=False),
    sa.Column('file_id', sa.String(length=255), nullable=False),
    sa.Column('sticker_format', sa.String(length=16), nullable=False),
    sa.Column('primary', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['pack_id'], ['emoji_packs.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('pack_emojis', schema=None) as batch_op:
        batch_op.create_index('ix_pack_emojis_pack_pos', ['pack_id', 'position'], unique=True)




def downgrade() -> None:

    with op.batch_alter_table('pack_emojis', schema=None) as batch_op:
        batch_op.drop_index('ix_pack_emojis_pack_pos')

    op.drop_table('pack_emojis')
    op.drop_table('pack_builds')
    op.drop_table('ui_pack_setting')
    op.drop_table('ui_pack_cache')
    op.drop_table('emoji_packs')

