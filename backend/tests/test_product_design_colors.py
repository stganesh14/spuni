import pytest
from conftest import login

from app.models import Product


@pytest.mark.asyncio
async def test_design_colors_are_display_only_and_separate_from_color_variants(client, db, catalog) -> None:
    token = await login(client, "admin@spuni.in", admin=True)
    existing_product = await db.get(Product, catalog["wallet"])
    response = await client.post(
        "/api/v1/admin/products",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "category_id": existing_product.category_id,
            "name": "Two-tone Tote",
            "slug": "two-tone-tote",
            "sku": "SPN-BG-TWO",
            "price_paise": 499900,
            "stock": 5,
            "colors": [
                {
                    "name": "Black",
                    "hex_code": "#171717",
                    "sort_order": 0,
                    "design_colors": [
                        {"name": "Black", "hex_code": "#171717", "sort_order": 0},
                        {"name": "Gold", "hex_code": "#C9A227", "sort_order": 1},
                    ],
                },
                {
                    "name": "Tan",
                    "hex_code": "#B87945",
                    "sort_order": 1,
                    "design_colors": [
                        {"name": "Tan", "hex_code": "#B87945", "sort_order": 0},
                        {"name": "Cream", "hex_code": "#F4E8D0", "sort_order": 1},
                    ],
                },
            ],
            "design_colors": [
                {"name": "Black", "hex_code": "#171717", "sort_order": 0},
                {"name": "Tan", "hex_code": "#B87945", "sort_order": 1},
            ],
        },
    )
    assert response.status_code == 201, response.text
    assert [color["name"] for color in response.json()["colors"]] == ["Black", "Tan"]
    assert [color["name"] for color in response.json()["colors"][0]["design_colors"]] == ["Black", "Gold"]
    assert [color["name"] for color in response.json()["design_colors"]] == ["Black", "Tan"]

    product = await client.get("/api/v1/products/two-tone-tote")
    assert product.status_code == 200, product.text
    assert [color["name"] for color in product.json()["colors"]] == ["Black", "Tan"]
    assert [color["name"] for color in product.json()["colors"][0]["design_colors"]] == ["Black", "Gold"]
    assert [color["name"] for color in product.json()["colors"][1]["design_colors"]] == ["Tan", "Cream"]
    assert [color["name"] for color in product.json()["design_colors"]] == ["Black", "Tan"]
