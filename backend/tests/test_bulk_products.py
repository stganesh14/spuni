from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from app.services.bulk_products import (
    HEADERS,
    LEGACY_HEADERS,
    PREVIOUS_HEADERS,
    build_template,
    image_path_parts,
    parse_workbook,
)


def _workbook_bytes(
    rows: list[dict[str, object]],
    headers: tuple[str, ...] = HEADERS,
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(header) for header in headers])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _product_row(**overrides: object) -> dict[str, object]:
    return {
        "category_slug": "wallets",
        "name": "Classic Wallet",
        "slug": "classic-wallet",
        "sku": "SPN-WL-001",
        "price_rupees": 3999,
        **overrides,
    }


def test_bulk_template_has_current_fields_and_folder_instructions() -> None:
    workbook = load_workbook(BytesIO(build_template()), data_only=True)
    instructions = workbook["Instructions"]
    assert workbook.sheetnames == ["Instructions", "Products"]
    assert tuple(cell.value for cell in workbook["Products"][1]) == HEADERS
    assert instructions["A4"].value == "1. Match folders to products"
    instruction_text = " ".join(
        str(cell.value) for row in instructions.iter_rows() for cell in row if cell.value is not None
    )
    assert "color_name and color_hex" in instruction_text
    assert "design_colors" in instruction_text
    assert "SKU/Common/" in instruction_text
    assert "SKU/Variants/" in instruction_text
    assert "no application limit" in instruction_text
    assert "color" not in HEADERS
    assert "design_colors" in HEADERS
    assert "child_category_slug" in HEADERS
    assert "common_images" not in HEADERS
    assert instructions.sheet_view.showGridLines is True
    assert workbook["Products"].sheet_view.showGridLines is True
    workbook.close()


def test_parse_previous_workbook_groups_variant_rows_and_keeps_filename_compatibility() -> None:
    rows = [
        _product_row(
            color_name="Black",
            color_hex="#171717",
            common_images="front.jpg",
            color_images="black-front.jpg;black-back.jpg",
        ),
        _product_row(color_name="Tan", color_hex="#B87945", common_images="front.jpg", color_images="tan-front.jpg"),
    ]

    products, errors = parse_workbook(_workbook_bytes(rows, PREVIOUS_HEADERS))
    [product] = products

    assert errors == []
    assert product["shared"]["price_paise"] == 399900
    assert product["design_colors"] == []
    assert product["common_images"] == ["front.jpg"]
    assert [color["name"] for color in product["colors"]] == ["Black", "Tan"]
    assert product["colors"][0]["images"] == ["black-front.jpg", "black-back.jpg"]


def test_parse_workbook_accepts_a_product_without_colors_or_images() -> None:
    products, errors = parse_workbook(_workbook_bytes([_product_row()]))
    [product] = products

    assert errors == []
    assert product["colors"] == []
    assert product["common_images"] == []
    assert product["design_colors"] == []
    assert product["shared"]["is_active"] is True
    assert product["shared"]["is_featured"] is False


def test_parse_workbook_accepts_legacy_headers_without_child_category() -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(LEGACY_HEADERS)
    row = _product_row()
    sheet.append([row.get(header) for header in LEGACY_HEADERS])
    output = BytesIO()
    workbook.save(output)

    products, errors = parse_workbook(output.getvalue())

    assert errors == []
    assert products[0]["shared"]["child_category_slug"] is None


def test_parse_workbook_reads_child_category_and_design_color_palette() -> None:
    row = _product_row(
        subcategory_slug="wallets-classic",
        child_category_slug="wallets-classic-bifold",
        design_colors="Black:#171717;Tan:#B87945",
    )

    products, errors = parse_workbook(_workbook_bytes([row]))
    [product] = products

    assert errors == []
    assert product["shared"]["child_category_slug"] == "wallets-classic-bifold"
    assert product["design_colors"] == [
        {"name": "Black", "hex_code": "#171717", "sort_order": 0},
        {"name": "Tan", "hex_code": "#B87945", "sort_order": 1},
    ]


def test_parse_workbook_assigns_design_colors_to_each_color_variant() -> None:
    rows = [
        _product_row(color_name="Black", color_hex="#171717", design_colors="Black:#171717;Gold:#C9A227"),
        _product_row(color_name="Tan", color_hex="#B87945", design_colors="Tan:#B87945;Cream:#F4E8D0"),
    ]

    products, errors = parse_workbook(_workbook_bytes(rows))
    [product] = products

    assert errors == []
    assert product["design_colors"] == []
    assert [
        [design["name"] for design in color["design_colors"]]
        for color in product["colors"]
    ] == [["Black", "Gold"], ["Tan", "Cream"]]


def test_parse_workbook_rejects_duplicate_design_color_names() -> None:
    products, errors = parse_workbook(
        _workbook_bytes(
            [
                _product_row(design_colors="Black:#171717; black:#B87945"),
            ]
        )
    )

    assert products == []
    assert "design color black is listed more than once" in errors[0]["message"]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("images/SPN-BG-001/Common/front.jpg", ("SPN-BG-001", "Common", "front.jpg")),
        ("SPN-BG-001/Tan/detail.jpg", ("SPN-BG-001", "Tan", "detail.jpg")),
        (
            "images/SPN-BG-001/Variants/Black/front.jpg",
            ("SPN-BG-001", "Variants", "Black", "front.jpg"),
        ),
    ],
)
def test_image_folder_paths_preserve_sku_color_and_images(path, expected) -> None:
    assert image_path_parts(path, {"spn-bg-001"}) == expected


def test_image_folder_paths_reject_traversal() -> None:
    assert image_path_parts("images/SPN-BG-001/../other/front.jpg", {"SPN-BG-001"}) is None


def test_parse_workbook_keeps_valid_products_when_another_product_has_bad_rows() -> None:
    rows = [
        _product_row(color_name="Black", color_hex="#171717"),
        _product_row(color_name="Tan", color_hex="#B87945", stock=4),
        _product_row(name="Travel Wallet", slug="travel-wallet", sku="SPN-WL-002"),
    ]

    products, errors = parse_workbook(_workbook_bytes(rows))

    assert [product["shared"]["sku"] for product in products] == ["SPN-WL-002"]
    assert errors == [
        {
            "row": 3,
            "sku": "SPN-WL-001",
            "message": "all rows for SKU SPN-WL-001 must have identical product details",
        }
    ]
