import json
from io import BytesIO

import pytest
from conftest import login
from openpyxl import Workbook
from PIL import Image

from app.services.bulk_products import HEADERS


def _workbook_bytes(rows: list[dict[str, object]]) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(HEADERS)
    for row in rows:
        sheet.append([row.get(header) for header in HEADERS])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _image_bytes(color: str) -> bytes:
    output = BytesIO()
    Image.new("RGB", (4, 4), color).save(output, format="PNG")
    return output.getvalue()


@pytest.mark.asyncio
async def test_bulk_upload_maps_sku_design_color_and_variant_folders(client, catalog) -> None:
    token = await login(client, "admin@spuni.in", admin=True)
    rows = [
        {
            "category_slug": "wallets",
            "name": "Multi-tone Travel Bag",
            "slug": "multi-tone-travel-bag",
            "sku": "SPN-BG-900",
            "price_rupees": 4999,
            "design_colors": "Black:#171717;Gold:#C9A227",
            "color_name": "Black",
            "color_hex": "#171717",
        },
        {
            "category_slug": "wallets",
            "name": "Multi-tone Travel Bag",
            "slug": "multi-tone-travel-bag",
            "sku": "SPN-BG-900",
            "price_rupees": 4999,
            "design_colors": "Tan:#B87945;Cream:#F4E8D0",
            "color_name": "Tan",
            "color_hex": "#B87945",
        },
    ]
    image_paths = [
        "catalog-images/SPN-BG-900/Common/front.png",
        "catalog-images/SPN-BG-900/Black/panel.png",
        "catalog-images/SPN-BG-900/Tan/panel.png",
        "catalog-images/SPN-BG-900/Variants/Black/black-version.png",
        "catalog-images/SPN-BG-900/Variants/Tan/tan-version.png",
    ]
    files = [
        (
            "workbook",
            (
                "products.xlsx",
                _workbook_bytes(rows),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        ),
        ("images", ("front.png", _image_bytes("white"), "image/png")),
        ("images", ("panel.png", _image_bytes("black"), "image/png")),
        ("images", ("panel.png", _image_bytes("tan"), "image/png")),
        ("images", ("black-version.png", _image_bytes("black"), "image/png")),
        ("images", ("tan-version.png", _image_bytes("tan"), "image/png")),
    ]
    response = await client.post(
        "/api/v1/admin/products/bulk-upload",
        headers={"Authorization": f"Bearer {token}"},
        data={"image_paths": json.dumps(image_paths)},
        files=files,
    )

    assert response.status_code == 201, response.text
    assert response.json()["created"] == 1
    assert response.json()["failed"] == 0

    product = await client.get("/api/v1/products/multi-tone-travel-bag")
    assert product.status_code == 200, product.text
    result = product.json()
    assert result["design_colors"] == []
    assert [color["name"] for color in result["colors"]] == ["Black", "Tan"]
    assert [
        [design["name"] for design in color["design_colors"]]
        for color in result["colors"]
    ] == [["Black", "Gold"], ["Tan", "Cream"]]
    assert len(result["images"]) == 5
    assert sum(image["color_id"] is not None for image in result["images"]) == 2
