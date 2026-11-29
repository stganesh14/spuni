import pytest

from app.api.routes.admin.catalog import _validate_category_hierarchy, _validate_product
from app.core.errors import AppError
from app.models import Category, Product
from app.schemas.admin import ProductIn


@pytest.mark.asyncio
async def test_child_categories_are_exposed_and_filter_products(client, db, catalog) -> None:
    wallet = await db.get(Product, catalog["wallet"])
    root = await db.get(Category, wallet.category_id)
    subcategory = Category(name="Classic Wallets", slug="wallets-classic", parent_id=root.id)
    db.add(subcategory)
    await db.flush()
    child = Category(name="Bifold Wallets", slug="wallets-classic-bifold", parent_id=subcategory.id)
    db.add(child)
    wallet.subcategory_id = subcategory.id
    wallet.child_category_id = child.id
    await db.commit()

    response = await client.get("/api/v1/categories/wallets")
    assert response.status_code == 200, response.text
    category = response.json()
    assert category["subcategories"][0]["subcategories"][0]["slug"] == "wallets-classic-bifold"

    response = await client.get("/api/v1/child-categories/wallets-classic-bifold")
    assert response.status_code == 200, response.text
    assert response.json()["parent"]["slug"] == "wallets-classic"

    response = await client.get("/api/v1/menu")
    assert response.status_code == 200, response.text
    menu_category = next(item for item in response.json()["categories"] if item["slug"] == "wallets")
    assert menu_category["subcategories"][0]["child_categories"][0]["slug"] == "wallets-classic-bifold"

    response = await client.get("/api/v1/products", params={"child_category": "wallets-classic-bifold"})
    assert response.status_code == 200, response.text
    assert [item["slug"] for item in response.json()["items"]] == ["classic-wallet"]


@pytest.mark.asyncio
async def test_child_category_product_assignment_is_validated_and_depth_is_limited(db, catalog) -> None:
    wallet = await db.get(Product, catalog["wallet"])
    root = await db.get(Category, wallet.category_id)
    subcategory = Category(name="Travel Wallets", slug="wallets-travel", parent_id=root.id)
    db.add(subcategory)
    await db.flush()
    child = Category(name="Passport Wallets", slug="wallets-travel-passport", parent_id=subcategory.id)
    db.add(child)
    await db.commit()

    body = ProductIn(
        category_id=root.id,
        subcategory_id=subcategory.id,
        child_category_id=child.id,
        name="Travel Wallet Test",
        slug="travel-wallet-test",
        sku="SPN-WL-TEST",
        price_paise=10000,
        stock=1,
    )
    await _validate_product(db, body)

    invalid = body.model_copy(update={"subcategory_id": None})
    with pytest.raises(AppError) as error:
        await _validate_product(db, invalid)
    assert error.value.code == "invalid_child_category"

    with pytest.raises(AppError) as depth_error:
        await _validate_category_hierarchy(db, child.id)
    assert depth_error.value.code == "invalid_parent_category"
