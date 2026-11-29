"""add product personalization and configurable GST price slabs

Revision ID: 0016
Revises: 0015
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "products",
        "is_customizable",
        new_column_name="is_personalizable",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=sa.text("true"),
    )
    op.execute("UPDATE products SET is_personalizable = true")

    op.add_column(
        "store_settings",
        sa.Column("personalization_fee_paise", sa.BigInteger(), server_default="19900", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_store_settings_personalization_fee_non_negative"),
        "store_settings",
        "personalization_fee_paise >= 0",
    )
    op.add_column(
        "store_settings",
        sa.Column(
            "gst_slabs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text(
                "jsonb_build_array("
                "jsonb_build_object('max_price_paise', 200000, 'rate_percent', 3), "
                "jsonb_build_object('max_price_paise', 1000000, 'rate_percent', 5), "
                "jsonb_build_object('max_price_paise', NULL, 'rate_percent', 18))"
            ),
            nullable=False,
        ),
    )

    op.add_column("orders", sa.Column("gst_paise", sa.BigInteger(), server_default="0", nullable=False))
    op.create_check_constraint(op.f("ck_orders_gst_non_negative"), "orders", "gst_paise >= 0")
    op.drop_constraint(op.f("ck_orders_total_consistent"), "orders", type_="check")
    op.create_check_constraint(
        op.f("ck_orders_total_consistent"),
        "orders",
        "total_paise = subtotal_paise + gst_paise + shipping_paise + gift_wrap_paise - wallet_redeemed_paise",
    )

    op.add_column("order_items", sa.Column("personalization_text", sa.String(length=60), nullable=True))
    op.add_column(
        "order_items",
        sa.Column("personalization_fee_paise", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column(
        "order_items",
        sa.Column("gst_rate_percent", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("order_items", sa.Column("gst_paise", sa.BigInteger(), server_default="0", nullable=False))
    op.drop_constraint(op.f("ck_order_items_line_total_consistent"), "order_items", type_="check")
    op.create_check_constraint(
        op.f("ck_order_items_line_total_consistent"),
        "order_items",
        "line_total_paise = (unit_price_paise + personalization_fee_paise) * quantity",
    )
    op.create_check_constraint(
        op.f("ck_order_items_personalization_fee_non_negative"),
        "order_items",
        "personalization_fee_paise >= 0",
    )
    op.create_check_constraint(
        op.f("ck_order_items_gst_rate_range"),
        "order_items",
        "gst_rate_percent BETWEEN 0 AND 100",
    )
    op.create_check_constraint(op.f("ck_order_items_gst_non_negative"), "order_items", "gst_paise >= 0")


def downgrade() -> None:
    bind = op.get_bind()
    has_personalized_orders = bind.execute(
        sa.text(
            "SELECT EXISTS ("
            "SELECT 1 FROM order_items "
            "WHERE personalization_fee_paise > 0 OR gst_paise > 0 OR personalization_text IS NOT NULL"
            ") OR EXISTS (SELECT 1 FROM orders WHERE gst_paise > 0)"
        )
    ).scalar()
    if has_personalized_orders:
        raise RuntimeError("Cannot downgrade while orders contain personalization or GST details.")

    op.drop_constraint(op.f("ck_order_items_gst_non_negative"), "order_items", type_="check")
    op.drop_constraint(op.f("ck_order_items_gst_rate_range"), "order_items", type_="check")
    op.drop_constraint(op.f("ck_order_items_personalization_fee_non_negative"), "order_items", type_="check")
    op.drop_constraint(op.f("ck_order_items_line_total_consistent"), "order_items", type_="check")
    op.create_check_constraint(
        op.f("ck_order_items_line_total_consistent"),
        "order_items",
        "line_total_paise = unit_price_paise * quantity",
    )
    op.drop_column("order_items", "gst_paise")
    op.drop_column("order_items", "gst_rate_percent")
    op.drop_column("order_items", "personalization_fee_paise")
    op.drop_column("order_items", "personalization_text")

    op.drop_constraint(op.f("ck_orders_total_consistent"), "orders", type_="check")
    op.create_check_constraint(
        op.f("ck_orders_total_consistent"),
        "orders",
        "total_paise = subtotal_paise + shipping_paise + gift_wrap_paise - wallet_redeemed_paise",
    )
    op.drop_constraint(op.f("ck_orders_gst_non_negative"), "orders", type_="check")
    op.drop_column("orders", "gst_paise")

    op.drop_column("store_settings", "gst_slabs")
    op.drop_constraint(
        op.f("ck_store_settings_personalization_fee_non_negative"), "store_settings", type_="check"
    )
    op.drop_column("store_settings", "personalization_fee_paise")

    op.alter_column(
        "products",
        "is_personalizable",
        new_column_name="is_customizable",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=sa.text("false"),
    )
