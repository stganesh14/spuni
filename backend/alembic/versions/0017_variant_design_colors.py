"""attach design-color combinations to selectable product colors

Revision ID: 0017
Revises: 0016
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "product_design_colors",
        sa.Column("product_color_id", sa.BigInteger(), nullable=True),
    )
    op.create_foreign_key(
        "fk_product_design_colors_product_color_id_product_colors",
        "product_design_colors",
        "product_colors",
        ["product_color_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(
        "ix_product_design_colors_product_color_id",
        "product_design_colors",
        ["product_color_id"],
    )
    op.drop_constraint("uq_product_design_color_name", "product_design_colors", type_="unique")
    op.create_unique_constraint(
        "uq_product_design_color_variant_name",
        "product_design_colors",
        ["product_color_id", "name"],
    )
    op.create_index(
        "uq_product_design_color_default_name",
        "product_design_colors",
        ["product_id", "name"],
        unique=True,
        postgresql_where=sa.text("product_color_id IS NULL"),
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_variant_colors = bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM product_design_colors WHERE product_color_id IS NOT NULL)")
    ).scalar()
    if has_variant_colors:
        raise RuntimeError("Cannot downgrade while product variants have design colors.")

    op.drop_index("uq_product_design_color_default_name", table_name="product_design_colors")
    op.drop_constraint("uq_product_design_color_variant_name", "product_design_colors", type_="unique")
    op.create_unique_constraint(
        "uq_product_design_color_name",
        "product_design_colors",
        ["product_id", "name"],
    )
    op.drop_index("ix_product_design_colors_product_color_id", table_name="product_design_colors")
    op.drop_constraint(
        "fk_product_design_colors_product_color_id_product_colors",
        "product_design_colors",
        type_="foreignkey",
    )
    op.drop_column("product_design_colors", "product_color_id")
