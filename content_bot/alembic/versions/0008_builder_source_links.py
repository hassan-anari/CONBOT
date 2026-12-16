"""final live remediation: builder-scoped source entries (direct source-link pack creation)

Existing open builds (draft/failed/creating) are migrated: their selected library emoji are copied into
builder-scoped entries and the selection/resolution ids are rewritten, so no in-progress build is lost.
Created/abandoned builds need no entries. No library pack, content or delivery record is changed.

Revision ID: 0008
Revises: 0007
"""
import json

import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('pack_build_entries',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('build_id', sa.Integer(), nullable=False),
    sa.Column('source_name', sa.String(length=64), nullable=False),
    sa.Column('source_title', sa.String(length=128), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('custom_emoji_id', sa.String(length=32), nullable=False),
    sa.Column('emoji', sa.String(length=32), nullable=False),
    sa.Column('file_id', sa.String(length=255), nullable=False),
    sa.Column('sticker_format', sa.String(length=16), nullable=False),
    sa.ForeignKeyConstraint(['build_id'], ['pack_builds.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('pack_build_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_pack_build_entries_build_id'), ['build_id'], unique=False)
        batch_op.create_index('ix_pack_build_entries_build_source', ['build_id', 'source_name', 'position'],
                              unique=True)
    bind = op.get_bind()
    builds = bind.execute(sa.text("SELECT id, source_pack_ids_json, selected_json, resolutions_json FROM pack_builds "
                                  "WHERE status IN ('draft', 'failed', 'creating')")).fetchall()
    for build_id, sources_json, selected_json, resolutions_json in builds:
        mapping: dict[int, int] = {}
        for pack_id in json.loads(sources_json or "[]"):
            pack = bind.execute(sa.text("SELECT short_name, title FROM emoji_packs WHERE id = :p"),
                                {"p": pack_id}).fetchone()
            if pack is None:
                continue
            rows = bind.execute(sa.text("SELECT id, position, custom_emoji_id, emoji, file_id, sticker_format "
                                        "FROM pack_emojis WHERE pack_id = :p ORDER BY position"),
                                {"p": pack_id}).fetchall()
            for old_id, position, cid, emoji, file_id, fmt in rows:
                result = bind.execute(sa.text(
                    "INSERT INTO pack_build_entries (build_id, source_name, source_title, position, custom_emoji_id, "
                    "emoji, file_id, sticker_format) VALUES (:b, :n, :t, :pos, :c, :e, :f, :fmt)"),
                    {"b": build_id, "n": pack[0], "t": (pack[1] or "")[:128], "pos": position, "c": cid, "e": emoji,
                     "f": file_id, "fmt": fmt})
                mapping[old_id] = result.lastrowid
        selected = [mapping[i] for i in json.loads(selected_json or "[]") if i in mapping]
        resolutions = {k: mapping[v] for k, v in json.loads(resolutions_json or "{}").items() if v in mapping}
        bind.execute(sa.text("UPDATE pack_builds SET selected_json = :s, resolutions_json = :r WHERE id = :b"),
                     {"s": json.dumps(selected), "r": json.dumps(resolutions, ensure_ascii=False), "b": build_id})


def downgrade() -> None:
    # Builds opened under 0008 reference entries; abandon unfinished ones (no library/content data touched).
    op.execute("UPDATE pack_builds SET status = 'abandoned' WHERE status IN ('draft', 'failed', 'creating') "
               "AND created_set = 0")
    with op.batch_alter_table('pack_build_entries', schema=None) as batch_op:
        batch_op.drop_index('ix_pack_build_entries_build_source')
        batch_op.drop_index(batch_op.f('ix_pack_build_entries_build_id'))
    op.drop_table('pack_build_entries')
