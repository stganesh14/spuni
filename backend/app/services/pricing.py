"""Server-side cart pricing. Client prices are never trusted."""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Category, Product, StoreSettings
from app.schemas.orders import CartLineIn, QuoteLine, QuoteOut


@dataclass
class PricedCart:
    lines: list[QuoteLine]
    products: dict[int, Product]
    subtotal_paise: int
    gst_paise: int
    shipping_paise: int
    gift_wrap_paise: int
    wallet_applied_paise: int
    total_paise: int
    reward_paise: int
    issues: list[str] = field(default_factory=list)


def merge_lines(items: list[CartLineIn]) -> dict[tuple[int, int | None, str | None], int]:
    merged: dict[tuple[int, int | None, str | None], int] = {}
    for item in items:
        key = (item.product_id, item.color_id, item.personalization_text)
        merged[key] = merged.get(key, 0) + item.quantity
    return merged


def gst_rate_for(price_paise: int, slabs: list[dict[str, int | None]]) -> int:
    for slab in slabs:
        maximum = slab["max_price_paise"]
        if maximum is None or price_paise <= maximum:
            return int(slab["rate_percent"])
    raise ValueError("GST price slabs do not cover this product price")


def shipping_for(subtotal: int, settings: StoreSettings) -> int:
    if subtotal <= 0 or subtotal >= settings.free_shipping_threshold_paise:
        return 0
    return settings.shipping_flat_paise


def max_redeemable(subtotal: int, balance: int, settings: StoreSettings, payable_before_wallet: int) -> int:
    cap = subtotal * settings.wallet_max_redeem_percent // 100
    return max(0, min(balance, cap, payable_before_wallet))


def reward_for(subtotal: int, wallet_applied: int, settings: StoreSettings) -> int:
    eligible = max(0, subtotal - wallet_applied)
    if subtotal < settings.wallet_tier_1_limit_paise:
        percent = settings.wallet_tier_1_percent
    elif subtotal < settings.wallet_tier_2_limit_paise:
        percent = settings.wallet_tier_2_percent
    elif subtotal <= settings.wallet_tier_3_limit_paise:
        percent = settings.wallet_tier_3_percent
    else:
        percent = settings.wallet_tier_4_percent
    reward = eligible * percent // 100
    return reward - reward % 100  # whole rupees only


async def price_cart(
    db: AsyncSession, *, items: list[CartLineIn], settings: StoreSettings, wallet_balance: int,
    use_wallet: bool, gift_wrap: bool, lock: bool = False,
) -> PricedCart:
    merged = merge_lines(items)
    product_ids = {product_id for product_id, _, _ in merged}
    query = (
        select(Product)
        .join(Product.category)
        .where(Product.id.in_(product_ids))
        .options(selectinload(Product.images), selectinload(Product.category), selectinload(Product.colors))
        .order_by(Product.id)
    )
    if lock:
        query = query.with_for_update(of=Product)
    products = {p.id: p for p in (await db.execute(query)).scalars().all()}

    lines: list[QuoteLine] = []
    issues: list[str] = []
    subtotal = 0
    gst_total = 0
    quantities_by_product: dict[int, int] = {}
    for (product_id, _, _), quantity in merged.items():
        quantities_by_product[product_id] = quantities_by_product.get(product_id, 0) + quantity
    for (product_id, color_id, personalization_text), quantity in merged.items():
        product = products.get(product_id)
        selected = next(
            (
                item for item in items
                if item.product_id == product_id
                and item.color_id == color_id
                and item.personalization_text == personalization_text
            ),
            None,
        )
        if product is None or not product.is_active or not isinstance(product.category, Category) \
                or not product.category.is_active:
            issues.append(f"An item in your bag is no longer available (#{product_id}).")
            continue
        available = min(product.stock, 10)
        issue = None
        if available <= 0:
            issue = "Out of stock"
        elif quantities_by_product[product_id] > available:
            issue = f"Only {available} left"
        selected_color = next(
            (color for color in product.colors if selected and color.id == selected.color_id), None
        )
        if product.colors and selected_color is None:
            if selected and selected.color_id is None and len(product.colors) == 1:
                selected_color = product.colors[0]
            else:
                issue = issue or "Choose a valid color"
        elif not product.colors and selected and selected.color_id is not None:
            issue = issue or "This product has no color options"
        if personalization_text is not None and not product.is_personalizable:
            issue = issue or "Personalization is not available for this product"
        personalization_fee = (
            settings.personalization_fee_paise
            if personalization_text is not None and product.is_personalizable
            else 0
        )
        color_images = [image for image in product.images if selected_color and image.color_id == selected_color.id]
        selected_image = next((image.url for image in color_images if image.is_primary), None)
        selected_image = selected_image or next((image.url for image in color_images), product.primary_image)
        line_total = (product.price_paise + personalization_fee) * quantity
        gst_rate = gst_rate_for(product.price_paise, settings.gst_slabs)
        line_gst = (line_total * gst_rate + 50) // 100
        lines.append(
            QuoteLine(
                product_id=product.id,
                color_id=selected_color.id if selected_color else None,
                color_name=selected_color.name if selected_color else None,
                personalization_text=personalization_text,
                name=product.name,
                slug=product.slug,
                image_url=selected_image,
                unit_price_paise=product.price_paise,
                personalization_fee_paise=personalization_fee,
                quantity=quantity,
                line_total_paise=line_total,
                gst_rate_percent=gst_rate,
                gst_paise=line_gst,
                available_quantity=available,
                issue=issue,
            )
        )
        if issue:
            issues.append(f"{product.name}: {issue.lower()}.")
        subtotal += line_total
        gst_total += line_gst

    shipping = shipping_for(subtotal, settings)
    wrap = settings.gift_wrap_paise if gift_wrap and subtotal > 0 else 0
    payable = subtotal + gst_total + shipping + wrap
    wallet_applied = max_redeemable(subtotal, wallet_balance, settings, payable) if use_wallet else 0
    return PricedCart(
        lines=lines,
        products=products,
        subtotal_paise=subtotal,
        gst_paise=gst_total,
        shipping_paise=shipping,
        gift_wrap_paise=wrap,
        wallet_applied_paise=wallet_applied,
        total_paise=payable - wallet_applied,
        reward_paise=reward_for(subtotal, wallet_applied, settings),
        issues=issues,
    )


def quote_out(priced: PricedCart, settings: StoreSettings, wallet_balance: int) -> QuoteOut:
    return QuoteOut(
        lines=priced.lines,
        subtotal_paise=priced.subtotal_paise,
        gst_paise=priced.gst_paise,
        shipping_paise=priced.shipping_paise,
        gift_wrap_paise=priced.gift_wrap_paise,
        wallet_balance_paise=wallet_balance,
        wallet_applied_paise=priced.wallet_applied_paise,
        total_paise=priced.total_paise,
        wallet_reward_estimate_paise=priced.reward_paise,
        free_shipping_threshold_paise=settings.free_shipping_threshold_paise,
        has_issues=bool(priced.issues),
    )
