"""Update leather copy to sustainable wording.

Revision ID: 0013
Revises: 0012
"""

from alembic import op


revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "UPDATE store_settings SET "
        "header_text_1 = REPLACE(REPLACE(header_text_1, 'Slaughter-free', 'Sustainable'), "
        "'slaughter-free', 'sustainable'), "
        "header_text_2 = REPLACE(REPLACE(header_text_2, 'Slaughter-free', 'Sustainable'), "
        "'slaughter-free', 'sustainable') "
        "WHERE header_text_1 ILIKE '%slaughter-free%' OR header_text_2 ILIKE '%slaughter-free%'"
    )
    op.execute(
        "UPDATE products SET "
        "short_description = REPLACE(REPLACE(short_description, 'Slaughter-free', 'Sustainable'), "
        "'slaughter-free', 'sustainable'), "
        "description = REPLACE(REPLACE(description, 'Slaughter-free', 'Sustainable'), "
        "'slaughter-free', 'sustainable'), "
        "material = REPLACE(REPLACE(material, 'Slaughter-free', 'Sustainable'), "
        "'slaughter-free', 'sustainable'), "
        "meta_description = REPLACE(REPLACE(meta_description, 'Slaughter-free', 'Sustainable'), "
        "'slaughter-free', 'sustainable') "
        "WHERE short_description ILIKE '%slaughter-free%' "
        "OR description ILIKE '%slaughter-free%' "
        "OR material ILIKE '%slaughter-free%' "
        "OR meta_description ILIKE '%slaughter-free%'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE store_settings SET "
        "header_text_1 = REPLACE(REPLACE(header_text_1, 'Sustainable leather', 'Slaughter-free leather'), "
        "'sustainable leather', 'slaughter-free leather'), "
        "header_text_2 = REPLACE(REPLACE(header_text_2, 'Sustainable leather', 'Slaughter-free leather'), "
        "'sustainable leather', 'slaughter-free leather') "
        "WHERE header_text_1 ILIKE '%sustainable leather%' "
        "OR header_text_2 ILIKE '%sustainable leather%'"
    )
    op.execute(
        "UPDATE products SET "
        "short_description = REPLACE(REPLACE(short_description, 'Sustainable leather', 'Slaughter-free leather'), "
        "'sustainable leather', 'slaughter-free leather'), "
        "description = REPLACE(REPLACE(description, 'Sustainable leather', 'Slaughter-free leather'), "
        "'sustainable leather', 'slaughter-free leather'), "
        "material = REPLACE(REPLACE(material, 'Sustainable leather', 'Slaughter-free leather'), "
        "'sustainable leather', 'slaughter-free leather'), "
        "meta_description = REPLACE(REPLACE(meta_description, 'Sustainable leather', 'Slaughter-free leather'), "
        "'sustainable leather', 'slaughter-free leather') "
        "WHERE short_description ILIKE '%sustainable leather%' "
        "OR description ILIKE '%sustainable leather%' "
        "OR material ILIKE '%sustainable leather%' "
        "OR meta_description ILIKE '%sustainable leather%'"
    )
