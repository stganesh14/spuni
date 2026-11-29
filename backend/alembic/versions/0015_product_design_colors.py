"""add non-selectable product design colors

Revision ID: 0015
Revises: 0014
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_design_colors",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("product_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("hex_code", sa.String(length=7), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.CheckConstraint("length(trim(name)) >= 1", name="product_design_color_name_len"),
        sa.CheckConstraint("hex_code ~ '^#[0-9A-Fa-f]{6}$'", name="product_design_color_hex_format"),
        sa.CheckConstraint("sort_order >= 0", name="product_design_color_sort_order_non_negative"),
        sa.UniqueConstraint("product_id", "name", name="uq_product_design_color_name"),
    )
    op.create_index(
        "ix_product_design_colors_product_id",
        "product_design_colors",
        ["product_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_product_design_colors_product_id", table_name="product_design_colors")
    op.drop_table("product_design_colors")
