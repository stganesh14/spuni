"""add optional third-level product category

Revision ID: 0014
Revises: 0013
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("child_category_id", sa.BigInteger(), nullable=True))
    op.create_index("ix_products_child_category_id", "products", ["child_category_id"], unique=False)
    op.create_foreign_key(
        "fk_products_child_category_id",
        "products",
        "categories",
        ["child_category_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_products_child_category_requires_subcategory",
        "products",
        "child_category_id IS NULL OR subcategory_id IS NOT NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_products_child_category_requires_subcategory",
        "products",
        type_="check",
    )
    op.drop_constraint("fk_products_child_category_id", "products", type_="foreignkey")
    op.drop_index("ix_products_child_category_id", table_name="products")
    op.drop_column("products", "child_category_id")
