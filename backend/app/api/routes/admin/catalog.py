"""Admin: categories, products, media, hero banners and launches."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import ValidationError
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from app.api.deps import DB, Admin, current_admin
from app.core.config import settings
from app.core.errors import AppError, Conflict, NotFound
from app.models import (
    Banner,
    Category,
    Launch,
    LaunchSubscription,
    OrderItem,
    Product,
    ProductColor,
    ProductDesignColor,
    ProductImage,
)
from app.schemas.admin import (
    AdminBannerOut,
    AdminCategoryOut,
    AdminLaunchOut,
    AdminProductOut,
    BannerIn,
    BulkProductUploadOut,
    CategoryIn,
    LaunchIn,
    LaunchNotifyIn,
    LaunchNotifyOut,
    LaunchSubscriberOut,
    ProductIn,
    StockAdjustIn,
)
from app.schemas.common import Page, paginate_meta
from app.services import bulk_products, media
from app.services import launches as launch_service

router = APIRouter(prefix="/admin", tags=["admin-catalog"], dependencies=[Depends(current_admin)])

MediaFolder = Literal["products", "categories", "launches", "banners", "blogs", "homepage"]


# -------------------------------------------------------------------- media


@router.post("/media/{folder}", status_code=201)
async def upload_media(folder: MediaFolder, file: Annotated[UploadFile, File()], db: DB) -> dict[str, str | int]:
    stored = await media.save_image(file, folder, db)
    await db.commit()
    return {"url": stored.url, "size_bytes": stored.size_bytes}


# --------------------------------------------------------------- categories


async def _category_out(db: DB, category: Category) -> AdminCategoryOut:
    subcategory_count = await db.scalar(
        select(func.count(Category.id)).where(Category.parent_id == category.id)
    ) or 0
    product_count = await db.scalar(select(func.count(Product.id)).where(
        or_(
            Product.category_id == category.id,
            Product.subcategory_id == category.id,
            Product.child_category_id == category.id,
        )
    )) or 0
    return AdminCategoryOut(
        id=category.id, name=category.name, slug=category.slug,
        tagline=category.tagline, description=category.description,
        image_url=category.image_url, banner_url=category.banner_url,
        sort_order=category.sort_order, is_active=category.is_active,
        show_in_menu=category.show_in_menu, product_count=product_count,
        parent_id=category.parent_id, subcategory_count=subcategory_count,
        subcategories=[], created_at=category.created_at, updated_at=category.updated_at,
    )


@router.get("/categories", response_model=list[AdminCategoryOut])
async def list_categories(db: DB) -> list[AdminCategoryOut]:
    rows = (await db.execute(select(Category).order_by(Category.sort_order, Category.name))).scalars().all()
    counts = dict((await db.execute(
        select(
            Category.id,
            func.count(Product.id),
        )
        .outerjoin(
            Product,
            or_(
                Product.category_id == Category.id,
                Product.subcategory_id == Category.id,
                Product.child_category_id == Category.id,
            ),
        )
        .group_by(Category.id)
    )).all())
    children: dict[int, list[Category]] = {}
    for category in rows:
        if category.parent_id is not None:
            children.setdefault(category.parent_id, []).append(category)

    def build(category: Category) -> AdminCategoryOut:
        subcategories = children.get(category.id, [])
        return AdminCategoryOut(
            id=category.id, name=category.name, slug=category.slug, tagline=category.tagline,
            description=category.description, image_url=category.image_url, banner_url=category.banner_url,
            sort_order=category.sort_order, is_active=category.is_active, show_in_menu=category.show_in_menu,
            product_count=int(counts.get(category.id, 0)), parent_id=category.parent_id,
            subcategory_count=len(subcategories),
            subcategories=[build(subcategory) for subcategory in subcategories],
            created_at=category.created_at, updated_at=category.updated_at,
        )

    return [build(category) for category in rows]


async def _validate_category_hierarchy(
    db: DB,
    parent_id: int | None,
    category_id: int | None = None,
) -> None:
    categories = (await db.execute(select(Category))).scalars().all()
    by_id = {category.id: category for category in categories}
    children: dict[int, list[int]] = {}
    for category in categories:
        if category.parent_id is not None:
            children.setdefault(category.parent_id, []).append(category.id)

    def depth(category_id: int) -> int:
        seen: set[int] = set()
        current_id: int | None = category_id
        result = -1
        while current_id is not None:
            if current_id in seen or current_id not in by_id:
                raise AppError("Choose a valid category parent.", code="invalid_parent_category")
            seen.add(current_id)
            result += 1
            current_id = by_id[current_id].parent_id
        return result

    parent_depth = -1
    if parent_id is not None:
        if parent_id not in by_id:
            raise AppError("Choose a valid category parent.", code="invalid_parent_category")
        parent_depth = depth(parent_id)
        if parent_depth >= 2:
            raise AppError("Categories can only be nested three levels deep.", code="invalid_parent_category")

    if category_id is None:
        return

    descendants: set[int] = set()
    pending = list(children.get(category_id, []))
    while pending:
        descendant_id = pending.pop()
        if descendant_id in descendants:
            raise AppError("The category hierarchy contains a cycle.", code="invalid_parent_category")
        descendants.add(descendant_id)
        pending.extend(children.get(descendant_id, []))
    if parent_id == category_id or parent_id in descendants:
        raise AppError("A category cannot be its own ancestor.", code="invalid_parent_category")

    subtree_height = 0
    pending_with_depth = [(child_id, 1) for child_id in children.get(category_id, [])]
    while pending_with_depth:
        child_id, child_depth = pending_with_depth.pop()
        subtree_height = max(subtree_height, child_depth)
        pending_with_depth.extend(
            (descendant_id, child_depth + 1) for descendant_id in children.get(child_id, [])
        )
    new_depth = parent_depth + 1
    if new_depth + subtree_height > 2:
        raise AppError("This change would make the category hierarchy deeper than three levels.",
                       code="invalid_parent_category")


async def _check_category_unique(db: DB, body: CategoryIn, exclude_id: int | None = None) -> None:
    query = select(Category.id).where(or_(Category.slug == body.slug, and_(
        Category.parent_id == body.parent_id,
        func.lower(Category.name) == body.name.lower(),
    )))
    if exclude_id:
        query = query.where(Category.id != exclude_id)
    if await db.scalar(query):
        raise Conflict("A category with this name or slug already exists.", code="duplicate_category")


@router.post("/categories", response_model=AdminCategoryOut, status_code=201)
async def create_category(body: CategoryIn, db: DB) -> AdminCategoryOut:
    await _check_category_unique(db, body)
    if body.parent_id:
        await _validate_category_hierarchy(db, body.parent_id)
        parent = await db.get(Category, body.parent_id)
        if body.image_url is None:
            body.image_url = parent.image_url
    category = Category(**body.model_dump())
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return await _category_out(db, category)


@router.put("/categories/{category_id}", response_model=AdminCategoryOut)
async def update_category(category_id: int, body: CategoryIn, db: DB) -> AdminCategoryOut:
    category = await db.get(Category, category_id)
    if category is None:
        raise NotFound("Category not found.")
    await _validate_category_hierarchy(db, body.parent_id, category_id)
    if category.parent_id != body.parent_id:
        rows = (await db.execute(select(Category.id, Category.parent_id))).all()
        descendants: dict[int, list[int]] = {}
        for nested_id, parent_id in rows:
            if parent_id is not None:
                descendants.setdefault(parent_id, []).append(nested_id)
        subtree_ids = {category_id}
        pending = [category_id]
        while pending:
            parent_id = pending.pop()
            for nested_id in descendants.get(parent_id, []):
                if nested_id not in subtree_ids:
                    subtree_ids.add(nested_id)
                    pending.append(nested_id)
        used_products = await db.scalar(
            select(func.count(Product.id)).where(
                or_(
                    Product.category_id.in_(subtree_ids),
                    Product.subcategory_id.in_(subtree_ids),
                    Product.child_category_id.in_(subtree_ids),
                )
            )
        )
        if used_products:
            raise Conflict(
                "Move this category's products to a compatible category before changing its parent.",
                code="category_in_use",
            )
    await _check_category_unique(db, body, exclude_id=category_id)
    for field, value in body.model_dump().items():
        setattr(category, field, value)
    await db.commit()
    await db.refresh(category)
    return await _category_out(db, category)


@router.delete("/categories/{category_id}", status_code=204)
async def delete_category(category_id: int, db: DB) -> Response:
    category = await db.get(Category, category_id)
    if category is None:
        raise NotFound("Category not found.")
    used_products = await db.scalar(
        select(func.count(Product.id)).where(
            or_(
                Product.category_id == category_id,
                Product.subcategory_id == category_id,
                Product.child_category_id == category_id,
            )
        )
    )
    subcategories = await db.scalar(select(func.count(Category.id)).where(Category.parent_id == category_id))
    if used_products or subcategories:
        raise Conflict("Move or delete this category's products and subcategories first, or hide the category instead.",
                       code="category_in_use")
    await db.delete(category)
    await db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------- products


def _product_out(product: Product) -> AdminProductOut:
    data = {c: getattr(product, c) for c in AdminProductOut.model_fields if hasattr(product, c)
            and c not in (
                "images", "colors", "design_colors", "category_name", "subcategory_name", "child_category_name"
            )}
    return AdminProductOut(**data, category_name=product.category.name,
                          subcategory_name=product.subcategory.name if product.subcategory else None,
                          child_category_name=(
                              product.child_category.name if product.child_category else None
                          ),
                           images=[{"id": i.id, "url": i.url, "alt": i.alt,
                                    "sort_order": i.sort_order, "color_id": i.color_id,
                                    "is_primary": i.is_primary}
                                   for i in product.images],
                           colors=[
                               {"id": c.id, "name": c.name, "hex_code": c.hex_code, "sort_order": c.sort_order}
                               for c in getattr(product, "colors", [])
                           ],
                           design_colors=[
                               {"id": c.id, "name": c.name, "hex_code": c.hex_code, "sort_order": c.sort_order}
                               for c in getattr(product, "design_colors", [])
                           ])


async def _load_product(db: DB, product_id: int) -> Product:
    product = (
        await db.execute(select(Product).where(Product.id == product_id)
                         .options(selectinload(Product.images), selectinload(Product.category),
                                 selectinload(Product.subcategory), selectinload(Product.child_category),
                                 selectinload(Product.colors), selectinload(Product.design_colors)))
    ).scalar_one_or_none()
    if product is None:
        raise NotFound("Product not found.")
    return product


@router.get("/products", response_model=Page[AdminProductOut])
async def list_products(
    db: DB,
    q: Annotated[str | None, Query(max_length=80)] = None,
    category_id: Annotated[int | None, Query(gt=0)] = None,
    status: Literal["all", "active", "inactive", "low_stock", "out_of_stock"] = "all",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> Page[AdminProductOut]:
    query = select(Product).options(
        selectinload(Product.images),
        selectinload(Product.category),
        selectinload(Product.subcategory),
        selectinload(Product.child_category),
        selectinload(Product.colors),
        selectinload(Product.design_colors),
    )
    if q:
        pattern = f"%{q.strip()}%"
        query = query.where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern), Product.slug.ilike(pattern)))
    if category_id:
        query = query.where(or_(
            Product.category_id == category_id,
            Product.subcategory_id == category_id,
            Product.child_category_id == category_id,
        ))
    if status == "active":
        query = query.where(Product.is_active.is_(True))
    elif status == "inactive":
        query = query.where(Product.is_active.is_(False))
    elif status == "low_stock":
        query = query.where(Product.stock.between(1, 5))
    elif status == "out_of_stock":
        query = query.where(Product.stock == 0)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (
        await db.execute(query.order_by(Product.sort_order, Product.id.desc())
                         .offset((page - 1) * page_size).limit(page_size))
    ).scalars().all()
    return Page[AdminProductOut](items=[_product_out(p) for p in rows], **paginate_meta(total, page, page_size))


@router.get("/products/bulk-template")
async def download_bulk_product_template() -> StreamingResponse:
    content = bulk_products.build_template()
    return StreamingResponse(
        iter([content]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="spuni-bulk-products-template.xlsx"'},
    )


@router.post("/products/bulk-upload", response_model=BulkProductUploadOut, status_code=201)
async def bulk_upload_products(
    workbook: Annotated[UploadFile, File()],
    db: DB,
    images: Annotated[list[UploadFile] | None, File()] = None,
) -> BulkProductUploadOut:
    workbook_data = await workbook.read(10 * 1024 * 1024 + 1)
    if len(workbook_data) > 10 * 1024 * 1024:
        raise AppError("The Excel workbook must be 10 MB or smaller.", code="file_too_large")
    parsed, errors = bulk_products.parse_workbook(workbook_data)

    image_uploads: dict[str, UploadFile] = {}
    duplicate_image_names: set[str] = set()
    warnings: list[str] = []
    for upload in images or []:
        name = upload.filename or ""
        if not name or "/" in name or "\\" in name or name in {".", ".."}:
            warnings.append(f"Ignored an uploaded image with an invalid filename: {name or '(empty filename)'}.")
            continue
        key = name.casefold()
        if key in image_uploads:
            duplicate_image_names.add(key)
        else:
            image_uploads[key] = upload
    if len(image_uploads) > 3600:
        raise AppError("Select no more than 3,600 image files.", code="bulk_limit_exceeded")
    categories = (await db.execute(select(Category))).scalars().all()
    categories_by_id = {category.id: category for category in categories}
    roots_by_slug = {category.slug: category for category in categories if category.parent_id is None}
    subcategories_by_parent_slug = {
        (parent.slug, category.slug): category
        for category in categories
        if category.parent_id is not None
        for parent in [categories_by_id.get(category.parent_id)]
        if parent is not None
    }
    child_categories_by_parent_slug = {
        (parent.parent_id, parent.slug, category.slug): category
        for category in categories
        if category.parent_id is not None
        for parent in [categories_by_id.get(category.parent_id)]
        if parent is not None and parent.parent_id is not None
    }

    products: list[tuple[ProductIn, dict[str, object], int]] = []
    seen_skus: set[str] = set()
    seen_slugs: set[str] = set()
    for item in parsed:
        shared = item["shared"]
        row_number = item["row"]
        try:
            category_slug = shared["category_slug"]
            subcategory_slug = shared["subcategory_slug"]
            child_category_slug = shared["child_category_slug"]
            category = roots_by_slug.get(category_slug)
            if category is None:
                raise ValueError(f"unknown top-level category slug: {category_slug}")
            subcategory = None
            if subcategory_slug:
                subcategory = subcategories_by_parent_slug.get((category_slug, subcategory_slug))
                if subcategory is None:
                    raise ValueError(f"unknown subcategory slug {subcategory_slug} under {category_slug}")
            child_category = None
            if child_category_slug:
                if subcategory is None:
                    raise ValueError("child_category_slug requires subcategory_slug")
                child_category = child_categories_by_parent_slug.get(
                    (category.id, subcategory_slug, child_category_slug)
                )
                if child_category is None:
                    raise ValueError(f"unknown child category slug {child_category_slug} under {subcategory_slug}")
            product_data = {key: value for key, value in shared.items()
                            if key not in {"category_slug", "subcategory_slug", "child_category_slug"}}
            product_data["category_id"] = category.id
            product_data["subcategory_id"] = subcategory.id if subcategory else None
            product_data["child_category_id"] = child_category.id if child_category else None
            product_data["colors"] = [
                {"name": color["name"], "hex_code": color["hex_code"], "sort_order": index}
                for index, color in enumerate(item["colors"])
            ]
            product = ProductIn.model_validate(product_data)
            if product.sku in seen_skus or product.slug in seen_slugs:
                raise ValueError("SKU and slug must each be unique within the workbook")
            seen_skus.add(product.sku)
            seen_slugs.add(product.slug)
            await _validate_product(db, product)
            products.append((product, item, row_number))
        except (ValueError, ValidationError, AppError) as exc:
            message = exc.message if isinstance(exc, AppError) else str(exc)
            errors.append({"row": row_number, "sku": shared.get("sku"), "message": message})

    referenced = {
        name.casefold()
        for _, item, _ in products
        for name in item["common_images"] + [filename for color in item["colors"] for filename in color["images"]]
    }
    unused = sorted(set(image_uploads) - referenced)
    if unused:
        warnings.append("Unused image files were ignored: " + ", ".join(unused[:20]))
    image_bytes: dict[str, bytes] = {}
    image_issues: dict[str, str] = {
        name: f"More than one uploaded image is named {image_uploads[name].filename}."
        for name in duplicate_image_names
        if name in image_uploads
    }
    total_bytes = 0
    max_image_bytes = settings.max_upload_mb * 1024 * 1024
    for name in referenced:
        upload = image_uploads.get(name)
        if upload is None:
            image_issues[name] = f"Referenced image {name} was not selected."
            continue
        if name in duplicate_image_names:
            continue
        data = await upload.read(max_image_bytes + 1)
        if len(data) > max_image_bytes:
            image_issues[name] = (
                f"Image {upload.filename} is too large. Maximum size is {settings.max_upload_mb} MB."
            )
            continue
        total_bytes += len(data)
        image_bytes[name] = data
    if total_bytes > 32 * 1024 * 1024:
        image_issues.update({
            name: "The referenced image files exceed the 32 MB total upload limit."
            for name in referenced
        })
        image_bytes.clear()

    created: list[dict[str, object]] = []
    for body, item, row_number in products:
        sku = body.sku
        image_names = item["common_images"] + [
            filename for color in item["colors"] for filename in color["images"]
        ]
        bad_images = list(dict.fromkeys(
            name for name in image_names if name.casefold() in image_issues
        ))
        if bad_images:
            errors.append({
                "row": row_number,
                "sku": sku,
                "message": "Image error: " + "; ".join(image_issues[name.casefold()] for name in bad_images),
            })
            continue

        product_result: dict[str, object] | None = None
        try:
            async with db.begin_nested():
                stored_urls: dict[str, str] = {}
                for name in image_names:
                    key = name.casefold()
                    if key not in stored_urls:
                        stored = await media.store_image_bytes(
                            image_bytes[key], "products", image_uploads[key].filename or name, db
                        )
                        stored_urls[key] = stored.url
                image_inputs = []
                is_first_image = True
                for name in item["common_images"]:
                    image_inputs.append({
                        "url": stored_urls[name.casefold()],
                        "alt": "".join(character for character in name if character.isprintable())[:160] or None,
                        "is_primary": is_first_image,
                    })
                    is_first_image = False
                for color in item["colors"]:
                    for name in color["images"]:
                        image_inputs.append({
                            "url": stored_urls[name.casefold()],
                            "alt": "".join(character for character in name if character.isprintable())[:160] or None,
                            "color_name": color["name"],
                            "is_primary": is_first_image,
                        })
                        is_first_image = False
                product_body = ProductIn.model_validate({**body.model_dump(), "images": image_inputs})
                product = Product(
                    **product_body.model_dump(exclude={"images", "colors", "design_colors"}),
                    images=[],
                    colors=[],
                    design_colors=[],
                )
                _sync_colors(product, product_body)
                _sync_design_colors(product, product_body)
                db.add(product)
                await db.flush()
                _apply_images(product, product_body)
                await db.flush()
                product_result = {"id": product.id, "name": product.name, "sku": product.sku}
        except AppError as exc:
            product_result = None
            errors.append({"row": row_number, "sku": sku, "message": exc.message})
        except ValidationError as exc:
            product_result = None
            errors.append({"row": row_number, "sku": sku, "message": str(exc)})
        except IntegrityError:
            product_result = None
            errors.append({
                "row": row_number,
                "sku": sku,
                "message": "This product conflicts with existing data (its SKU or slug may already exist).",
            })
        if product_result is not None:
            created.append(product_result)
    await db.commit()
    failed_keys = {str(error["sku"]).casefold() for error in errors if error.get("sku")}
    failed_without_sku = sum(1 for error in errors if not error.get("sku"))
    return BulkProductUploadOut(
        created=len(created),
        failed=len(failed_keys) + failed_without_sku,
        products=created,
        errors=errors,
        warnings=warnings,
    )


@router.get("/products/{product_id}", response_model=AdminProductOut)
async def get_product(product_id: int, db: DB) -> AdminProductOut:
    return _product_out(await _load_product(db, product_id))


async def _validate_product(db: DB, body: ProductIn, exclude_id: int | None = None) -> None:
    category = await db.get(Category, body.category_id)
    if category is None or category.parent_id is not None:
        raise AppError("Choose a valid category.", code="invalid_category")
    if body.subcategory_id:
        subcategory = await db.get(Category, body.subcategory_id)
        if subcategory is None or subcategory.parent_id != body.category_id:
            raise AppError("Choose a subcategory from the selected category.", code="invalid_subcategory")
    if body.child_category_id:
        child_category = await db.get(Category, body.child_category_id)
        if (
            body.subcategory_id is None
            or child_category is None
            or child_category.parent_id != body.subcategory_id
        ):
            raise AppError(
                "Choose a child category from the selected subcategory.",
                code="invalid_child_category",
            )
    query = select(Product.id).where(or_(Product.slug == body.slug, Product.sku == body.sku))
    if exclude_id:
        query = query.where(Product.id != exclude_id)
    if await db.scalar(query):
        raise Conflict("Another product already uses this slug or SKU.", code="duplicate_product")


def _apply_images(product: Product, body: ProductIn) -> list[str]:
    """Sync images with the payload; returns URLs to delete after commit."""
    colors_by_name = {color.name.strip().casefold(): color.id for color in product.colors}
    color_ids = {color.id for color in product.colors}
    keep = {img.url for img in body.images}
    removed = []
    for existing in list(product.images):
        if existing.url not in keep:
            product.images.remove(existing)
            removed.append(existing.url)
    by_url = {img.url: img for img in product.images}
    for index, image in enumerate(body.images):
        color_id = image.color_id
        if image.color_name:
            color_id = colors_by_name.get(image.color_name.strip().casefold())
            if color_id is None:
                raise AppError("Choose a color belonging to this product.", code="invalid_product_color")
        elif color_id is not None and color_id not in color_ids:
            raise AppError("Choose a color belonging to this product.", code="invalid_product_color")
        row = by_url.get(image.url)
        if row is None:
            product.images.append(ProductImage(
                url=image.url, alt=image.alt, sort_order=index,
                color_id=color_id, is_primary=image.is_primary,
            ))
        else:
            row.alt, row.sort_order, row.color_id, row.is_primary = (
                image.alt, index, color_id, image.is_primary
            )
    return removed


def _sync_colors(product: Product, body: ProductIn) -> None:
    submitted_names = {color.name.strip().lower(): color for color in body.colors}
    for existing in list(product.colors):
        key = existing.name.strip().lower()
        incoming = submitted_names.pop(key, None)
        if incoming is None:
            product.colors.remove(existing)
        else:
            existing.name = incoming.name.strip()
            existing.hex_code = incoming.hex_code
            existing.sort_order = incoming.sort_order
    for incoming in submitted_names.values():
        product.colors.append(ProductColor(
            name=incoming.name.strip(),
            hex_code=incoming.hex_code,
            sort_order=incoming.sort_order,
        ))


def _sync_design_colors(product: Product, body: ProductIn) -> None:
    submitted_names = {color.name.strip().casefold(): color for color in body.design_colors}
    for existing in list(product.design_colors):
        key = existing.name.strip().casefold()
        incoming = submitted_names.pop(key, None)
        if incoming is None:
            product.design_colors.remove(existing)
        else:
            existing.name = incoming.name.strip()
            existing.hex_code = incoming.hex_code
            existing.sort_order = incoming.sort_order
    for incoming in submitted_names.values():
        product.design_colors.append(ProductDesignColor(
            name=incoming.name.strip(),
            hex_code=incoming.hex_code,
            sort_order=incoming.sort_order,
        ))


@router.post("/products", response_model=AdminProductOut, status_code=201)
async def create_product(body: ProductIn, db: DB) -> AdminProductOut:
    await _validate_product(db, body)
    product = Product(
        **body.model_dump(exclude={"images", "colors", "design_colors"}),
        images=[],
        colors=[],
        design_colors=[],
    )
    _sync_colors(product, body)
    _sync_design_colors(product, body)
    db.add(product)
    await db.flush()
    _apply_images(product, body)
    await db.commit()
    return _product_out(await _load_product(db, product.id))


@router.put("/products/{product_id}", response_model=AdminProductOut)
async def update_product(product_id: int, body: ProductIn, db: DB) -> AdminProductOut:
    product = await _load_product(db, product_id)
    await _validate_product(db, body, exclude_id=product_id)
    for field, value in body.model_dump(exclude={"images", "colors", "design_colors"}).items():
        setattr(product, field, value)
    _sync_colors(product, body)
    _sync_design_colors(product, body)
    await db.flush()
    removed = _apply_images(product, body)
    await db.commit()
    for url in removed:
        media.delete_media(url)
    db.expunge(product)
    return _product_out(await _load_product(db, product_id))


@router.patch("/products/{product_id}/stock", response_model=AdminProductOut)
async def set_stock(product_id: int, body: StockAdjustIn, db: DB) -> AdminProductOut:
    product = (await db.execute(select(Product).where(Product.id == product_id).with_for_update())).scalar_one_or_none()
    if product is None:
        raise NotFound("Product not found.")
    product.stock = body.stock
    await db.commit()
    db.expunge(product)
    return _product_out(await _load_product(db, product_id))


@router.delete("/products/{product_id}", status_code=204)
async def delete_product(product_id: int, db: DB) -> Response:
    product = await _load_product(db, product_id)
    if await db.scalar(select(func.count(OrderItem.id)).where(OrderItem.product_id == product_id)):
        # Keep order history intact: archive instead of deleting.
        product.is_active = False
        await db.commit()
        return Response(status_code=204)
    urls = [image.url for image in product.images]
    await db.delete(product)
    await db.commit()
    for url in urls:
        media.delete_media(url)
    return Response(status_code=204)


# ------------------------------------------------------------------ banners


@router.get("/banners", response_model=list[AdminBannerOut])
async def list_banners(db: DB) -> list[AdminBannerOut]:
    rows = (await db.execute(select(Banner).order_by(Banner.sort_order, Banner.id))).scalars().all()
    return [AdminBannerOut.model_validate(b) for b in rows]


@router.post("/banners", response_model=AdminBannerOut, status_code=201)
async def create_banner(body: BannerIn, db: DB) -> AdminBannerOut:
    banner = Banner(**body.model_dump())
    db.add(banner)
    await db.commit()
    await db.refresh(banner)
    return AdminBannerOut.model_validate(banner)


@router.put("/banners/{banner_id}", response_model=AdminBannerOut)
async def update_banner(banner_id: int, body: BannerIn, db: DB) -> AdminBannerOut:
    banner = await db.get(Banner, banner_id)
    if banner is None:
        raise NotFound("Banner not found.")
    old_image = banner.image_url
    for field, value in body.model_dump().items():
        setattr(banner, field, value)
    await db.commit()
    if old_image != body.image_url:
        media.delete_media(old_image)
    await db.refresh(banner)
    return AdminBannerOut.model_validate(banner)


@router.delete("/banners/{banner_id}", status_code=204)
async def delete_banner(banner_id: int, db: DB) -> Response:
    banner = await db.get(Banner, banner_id)
    if banner is None:
        raise NotFound("Banner not found.")
    image = banner.image_url
    await db.delete(banner)
    await db.commit()
    media.delete_media(image)
    return Response(status_code=204)


# ----------------------------------------------------------------- launches


async def _launch_out(db: DB, launch: Launch) -> AdminLaunchOut:
    out = AdminLaunchOut.model_validate(launch)
    base = select(func.count(LaunchSubscription.id)).where(LaunchSubscription.launch_id == launch.id,
                                                           LaunchSubscription.unsubscribed_at.is_(None))
    out.subscriber_count = await db.scalar(base) or 0
    out.pending_count = await db.scalar(base.where(LaunchSubscription.notified_at.is_(None))) or 0
    return out


async def _validate_launch(db: DB, body: LaunchIn, exclude_id: int | None = None) -> None:
    query = select(Launch.id).where(Launch.slug == body.slug)
    if exclude_id:
        query = query.where(Launch.id != exclude_id)
    if await db.scalar(query):
        raise Conflict("Another launch already uses this slug.", code="duplicate_launch")
    if body.category_id and await db.get(Category, body.category_id) is None:
        raise AppError("Choose a valid category.", code="invalid_category")
    if body.product_id and await db.get(Product, body.product_id) is None:
        raise AppError("Choose a valid product.", code="invalid_product")


@router.get("/launches", response_model=list[AdminLaunchOut])
async def list_launches(db: DB) -> list[AdminLaunchOut]:
    rows = (await db.execute(select(Launch).order_by(Launch.sort_order, Launch.launch_at.desc().nulls_last())))\
        .scalars().all()
    return [await _launch_out(db, launch) for launch in rows]


@router.post("/launches", response_model=AdminLaunchOut, status_code=201)
async def create_launch(body: LaunchIn, db: DB) -> AdminLaunchOut:
    await _validate_launch(db, body)
    launch = Launch(**body.model_dump())
    db.add(launch)
    await db.commit()
    await db.refresh(launch)
    return await _launch_out(db, launch)


@router.put("/launches/{launch_id}", response_model=AdminLaunchOut)
async def update_launch(launch_id: int, body: LaunchIn, db: DB) -> AdminLaunchOut:
    launch = await db.get(Launch, launch_id)
    if launch is None:
        raise NotFound("Launch not found.")
    await _validate_launch(db, body, exclude_id=launch_id)
    for field, value in body.model_dump().items():
        setattr(launch, field, value)
    await db.commit()
    await db.refresh(launch)
    return await _launch_out(db, launch)


@router.delete("/launches/{launch_id}", status_code=204)
async def delete_launch(launch_id: int, db: DB) -> Response:
    launch = await db.get(Launch, launch_id)
    if launch is None:
        raise NotFound("Launch not found.")
    await db.delete(launch)
    await db.commit()
    return Response(status_code=204)


@router.get("/launches/{launch_id}/subscribers", response_model=list[LaunchSubscriberOut])
async def launch_subscribers(launch_id: int, db: DB) -> list[LaunchSubscriberOut]:
    rows = (
        await db.execute(select(LaunchSubscription).where(LaunchSubscription.launch_id == launch_id)
                         .order_by(LaunchSubscription.created_at.desc()).limit(5000))
    ).scalars().all()
    return [LaunchSubscriberOut.model_validate(r) for r in rows]


@router.post("/launches/{launch_id}/notify", response_model=LaunchNotifyOut)
async def notify_launch(launch_id: int, body: LaunchNotifyIn, db: DB, _: Admin) -> LaunchNotifyOut:
    queued = await launch_service.notify_subscribers(db, launch_id, message=body.message,
                                                     mark_launched=body.mark_launched)
    return LaunchNotifyOut(
        queued=queued,
        message=f"Queued {queued} notification email{'s' if queued != 1 else ''}." if queued
        else "Everyone subscribed has already been notified.",
    )
