"""
Direct-Postgres loader for the killa-be schema.

Uses psycopg2 (same stack as their db_connection.py).
Joins:
  product_table  (productId, productName, productUrl, brandId, tags JSONB, metadata JSONB)
  fashion_product_spandey  (productId → embedding + tag-derived fields)
  brand_table  (brandId, brandName, ...)

Falls back to synthetic if connection fails or returns nothing.
"""
import os
import json
import logging
import numpy as np
from typing import List, Tuple, Optional, Any, Dict

logger = logging.getLogger(__name__)


# ============================================================================
# CONNECTION
# ============================================================================
def get_pg_connection():
    """Connect via psycopg2. Returns None if not configured or connection fails."""
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except ImportError:
        logger.warning("psycopg2 not installed. Run: pip install psycopg2-binary")
        return None

    db_url = os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")
    try:
        if db_url:
            conn = psycopg2.connect(db_url)
        else:
            host = os.environ.get("DB_HOST")
            if not host:
                logger.info("No DB connection configured (set SUPABASE_DB_URL or DB_HOST)")
                return None
            conn = psycopg2.connect(
                host=host,
                user=os.environ.get("DB_USER", "postgres"),
                password=os.environ.get("DB_PASSWORD"),
                database=os.environ.get("DB_NAME", "postgres"),
                port=int(os.environ.get("DB_PORT", "5432")),
            )
        return conn
    except Exception as e:
        logger.warning(f"Failed to connect to Postgres: {e}")
        return None


# ============================================================================
# SCHEMA HELPERS
# ============================================================================
def discover_columns(conn, table_name: str) -> List[Dict[str, str]]:
    """Return list of {name, data_type, udt_name} for a table."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name, data_type, udt_name
            FROM information_schema.columns
            WHERE table_name = %s
            ORDER BY ordinal_position
            """,
            (table_name,),
        )
        rows = cur.fetchall()
    return [{"name": r[0], "data_type": r[1], "udt_name": r[2]} for r in rows]


def find_first_present(columns: List[Dict], candidates: List[str]) -> Optional[str]:
    """Return the first column name present in `columns` matching any candidate (case-insensitive)."""
    name_set = {c["name"].lower() for c in columns}
    name_map = {c["name"].lower(): c["name"] for c in columns}
    for cand in candidates:
        if cand.lower() in name_set:
            return name_map[cand.lower()]
    return None


# ============================================================================
# EMBEDDING NORMALISATION
# ============================================================================
def _parse_embedding(emb_raw) -> Optional[np.ndarray]:
    """Convert pgvector / array / list / string → normalised float32 ndarray."""
    if emb_raw is None:
        return None

    if isinstance(emb_raw, str):
        s = emb_raw.strip()
        if s.startswith("["):
            s = s[1:]
        if s.endswith("]"):
            s = s[:-1]
        try:
            emb_raw = [float(x) for x in s.split(",")]
        except Exception:
            return None

    try:
        arr = np.array(emb_raw, dtype="float32")
    except Exception:
        return None
    if arr.ndim != 1 or arr.size == 0:
        return None
    n = np.linalg.norm(arr)
    if n == 0:
        return None
    return arr / n


# ============================================================================
# TAG / METADATA EXTRACTION FROM JSONB
# ============================================================================
def _coerce_list(val) -> List[str]:
    if val is None:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if x is not None and str(x).strip()]
    if isinstance(val, str):
        if "," in val:
            return [x.strip() for x in val.split(",") if x.strip()]
        return [val.strip()] if val.strip() else []
    if isinstance(val, dict):
        # sometimes tags are {"value": ..., "confidence": ...}
        if "value" in val:
            return _coerce_list(val["value"])
        return [str(val)]
    return [str(val)]


def _extract_image_url(metadata: dict, top_level_columns: dict) -> Optional[str]:
    """Try to find an image URL across multiple possible locations."""
    # Direct top-level columns first — covers killa-be's productImageUrl
    image_keys = [
        "productImageUrl", "productimageurl", "product_image_url",
        "image_url", "imageUrl", "image", "imgUrl",
        "thumbnail_url", "thumbnailUrl", "primary_image",
    ]
    for k in image_keys:
        if top_level_columns.get(k):
            return str(top_level_columns[k])
    # Inside metadata JSONB
    if not isinstance(metadata, dict):
        return None
    for k in image_keys + ["img", "thumbnail", "primaryImage", "main_image",
                            "mainImage", "picture", "photo"]:
        if k in metadata and metadata[k]:
            v = metadata[k]
            if isinstance(v, list) and v:
                return str(v[0])
            return str(v)
    # Sometimes nested: metadata.images = [{"url": ...}, ...]
    images = metadata.get("images") or metadata.get("Images")
    if isinstance(images, list) and images:
        first = images[0]
        if isinstance(first, dict):
            for k in ["url", "src", "href"]:
                if k in first:
                    return str(first[k])
        elif isinstance(first, str):
            return first
    return None


def _infer_price_band(price: int) -> str:
    if price < 1500:
        return "low"
    if price < 3500:
        return "mid"
    return "high"


def _row_to_canonical(row: dict, fps_row: Optional[dict], schema_hints: dict) -> Optional[dict]:
    """
    Map a (product_table row, fashion_product_spandey row) pair to canonical product schema.
    """
    pid = row.get(schema_hints["pt_id_col"])
    if not pid:
        return None

    title = (
        row.get(schema_hints["pt_name_col"])
        or row.get("productname")
        or row.get("product_name")
        or "Untitled"
    )

    # Tags JSONB — top-level keys vary; try to populate canonical fields
    tags_jsonb = row.get("tags") or {}
    metadata_jsonb = row.get("metadata") or {}
    fps_jsonb = fps_row or {}

    # Best-effort tag extraction. If killa-be tags are structured like
    # {"aesthetic": [...], "occasion": [...]} we use them directly. If they're
    # nested differently, we look in fashion_product_spandey too.
    def get_tag_field(*keys):
        for src in (tags_jsonb, metadata_jsonb, fps_jsonb):
            if not isinstance(src, dict):
                continue
            for k in keys:
                if k in src and src[k] is not None:
                    return src[k]
        return None

    raw_category = _coerce_list(get_tag_field("category", "garment", "product_type", "productType", "type"))
    raw_subcategory = _coerce_list(get_tag_field("subcategory", "sub_category", "subCategory"))

    aesthetic_terms = (
        _coerce_list(get_tag_field("aesthetic", "vibe", "vibes", "style", "aesthetics"))
        + _coerce_list(get_tag_field("mood", "moods"))
        + _coerce_list(get_tag_field("subculture"))
    )

    tag_fingerprint = {
        "garment": raw_subcategory or raw_category,
        "aesthetic": aesthetic_terms,
        "occasion": _coerce_list(get_tag_field("occasion", "occasions", "use_case")),
        "color_family": _coerce_list(get_tag_field("color_family", "colors", "color", "colour")),
        "fit": _coerce_list(get_tag_field("fit", "fit_type", "silhouette", "silhouette_shape")),
        "season": _coerce_list(get_tag_field("season", "seasonality", "seasons")) or ["all-season"],
        "price_band": None,  # set below
    }

    # Price — killa-be stores prices as JSONB {currency, originalValue, discountValue}
    prices_jsonb = row.get("prices") if isinstance(row.get("prices"), dict) else {}
    price_raw = (
        prices_jsonb.get("discountValue")
        or prices_jsonb.get("originalValue")
        or row.get("price_inr")
        or row.get("price")
        or metadata_jsonb.get("price")
        or 0
    )
    try:
        price = int(float(price_raw)) if price_raw not in (None, "") else 0
    except (TypeError, ValueError):
        price = 0
    tag_fingerprint["price_band"] = _infer_price_band(price)

    # Brand
    brand = (
        row.get("brandname")
        or row.get("brandName")
        or row.get("brand_name")
        or metadata_jsonb.get("brand")
        or "Unknown"
    )

    # Image URL
    image_url = _extract_image_url(metadata_jsonb, row)
    if not image_url and fps_row:
        image_url = _extract_image_url(fps_row.get("metadata") if isinstance(fps_row.get("metadata"), dict) else {}, fps_row)

    # Slot — try high-level category first (killa-be uses topwear/bottomwear/etc),
    # then fall back to subcategory matched against GARMENT_TO_SLOT
    from .catalog import GARMENT_TO_SLOT
    CATEGORY_TO_SLOT = {
        "topwear": "top", "top": "top", "tops": "top",
        "bottomwear": "bottom", "bottom": "bottom", "bottoms": "bottom",
        "dress": "dress", "dresses": "dress",
        "footwear": "footwear", "shoes": "footwear",
        "outerwear": "outer", "outer": "outer",
        "accessory": "accessory", "accessories": "accessory",
        "jewelry": "accessory", "jewellery": "accessory",
        "suit": "set", "set": "set", "co-ord-set": "set", "co-ord": "set",
        "swimwear": "set", "jumpsuit": "set",
    }
    slot = None
    for cat in raw_category:
        key = str(cat).lower().strip()
        if key in CATEGORY_TO_SLOT:
            slot = CATEGORY_TO_SLOT[key]
            break
    if slot is None:
        for g in raw_subcategory:
            key = str(g).lower().strip().replace(" ", "-")
            if key in GARMENT_TO_SLOT:
                slot = GARMENT_TO_SLOT[key]
                break
    if slot is None:
        slot = "top"
    tag_fingerprint["slot"] = slot

    return {
        "product_id": str(pid),
        "title": str(title),
        "brand": str(brand),
        "price_inr": price,
        "image_url": image_url,
        "raw_attributes": {
            "color": ", ".join(tag_fingerprint["color_family"]),
            "size_options": _coerce_list(get_tag_field("size_options", "sizes")) or ["S", "M", "L"],
            "url": row.get("producturl") or row.get("productUrl") or row.get("url"),
        },
        "tag_fingerprint": tag_fingerprint,
        "tag_confidence": {},
        "world_model_links": {"aesthetic_clusters": [], "trend_velocity": 0.5},
        "popularity": {
            "saves_30d": int(metadata_jsonb.get("saves_30d", 0) or 0),
            "purchases_30d": int(metadata_jsonb.get("purchases_30d", 0) or 0),
        },
        "_archetype": "unknown",  # filled by cluster assignment
    }


# ============================================================================
# MAIN LOADER
# ============================================================================
def load_products_from_pg(
    conn, limit: int = 5000,
    products_table: str = "product_table",
    embeddings_table: str = "fashion_product_spandey",
) -> Tuple[List[dict], np.ndarray]:
    """
    JOIN product_table and fashion_product_spandey, return (canonical_products, embedding_matrix).
    Discovers schema dynamically; logs hints for missing fields.
    """
    pt_cols = discover_columns(conn, products_table)
    fps_cols = discover_columns(conn, embeddings_table)

    # If the configured embeddings table doesn't exist, try common alternatives
    if not fps_cols:
        for alt in ["fashion_product", "fashion_product_spandey", "product_embeddings", "embeddings"]:
            if alt == embeddings_table:
                continue
            alt_cols = discover_columns(conn, alt)
            if alt_cols:
                logger.info(f"Embeddings table '{embeddings_table}' not found, using '{alt}' instead")
                embeddings_table = alt
                fps_cols = alt_cols
                break

    if not pt_cols:
        logger.warning(f"Table '{products_table}' not found")
        return [], np.zeros((0, 1536), dtype="float32")
    if not fps_cols:
        logger.warning(f"No embeddings table found — products will load without embeddings")

    # Identify key columns
    pt_id_col = find_first_present(pt_cols, ["productId", "productid", "product_id", "id"])
    pt_name_col = find_first_present(pt_cols, ["productName", "productname", "product_name", "name", "title"])
    fps_id_col = find_first_present(fps_cols, ["productId", "productid", "product_id", "id"]) if fps_cols else None
    fps_emb_col = find_first_present(
        fps_cols,
        ["tags_embedding", "embedding", "embedding_joint", "vector", "embeddings", "embedding_vector", "tag_embedding", "image_embedding"]
    ) if fps_cols else None

    if not pt_id_col:
        logger.error(f"Could not find productId column in {products_table}; columns are: {[c['name'] for c in pt_cols]}")
        return [], np.zeros((0, 1536), dtype="float32")

    schema_hints = {
        "pt_id_col": pt_id_col,
        "pt_name_col": pt_name_col,
        "fps_id_col": fps_id_col,
        "fps_emb_col": fps_emb_col,
    }
    logger.info(f"Schema hints: {schema_hints}")

    # Build query: LEFT JOIN so we can see products even if embedding missing (for diagnostics)
    if fps_id_col and fps_emb_col:
        # Quote columns since postgres treats unquoted as lowercase
        select_pt = ", ".join([f'pt."{c["name"]}"' for c in pt_cols])
        select_fps = ", ".join([
            f'fps."{c["name"]}" AS "fps_{c["name"]}"'
            for c in fps_cols
            if c["name"] != fps_id_col  # avoid duplicate join column
        ])
        query = f"""
            SELECT {select_pt}, {select_fps}
            FROM {products_table} pt
            INNER JOIN {embeddings_table} fps ON pt."{pt_id_col}" = fps."{fps_id_col}"
            LIMIT {int(limit)}
        """
    else:
        # No embeddings table — load products only (will fail later when we need vectors)
        select_pt = ", ".join([f'"{c["name"]}"' for c in pt_cols])
        query = f"SELECT {select_pt} FROM {products_table} LIMIT {int(limit)}"

    logger.info(f"Querying products...")
    try:
        from psycopg2.extras import RealDictCursor
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(query)
        rows = cur.fetchall()
        cur.close()
    except Exception as e:
        logger.error(f"Query failed: {e}")
        return [], np.zeros((0, 1536), dtype="float32")

    logger.info(f"Got {len(rows)} rows from JOIN")

    products = []
    embeddings = []
    skipped_no_emb = 0
    skipped_bad = 0

    for row in rows:
        # Normalise embedding from fps_<col_name> if present
        emb_key = f"fps_{fps_emb_col}" if fps_emb_col else None
        emb_raw = row.get(emb_key) if emb_key else None
        emb = _parse_embedding(emb_raw)
        if emb is None:
            skipped_no_emb += 1
            continue

        # Build fps_row dict from the fps_-prefixed keys
        fps_row = {
            k[4:]: v for k, v in row.items() if k.startswith("fps_")
        } if fps_id_col else {}

        try:
            p = _row_to_canonical(dict(row), fps_row, schema_hints)
            if p is None:
                skipped_bad += 1
                continue
            products.append(p)
            embeddings.append(emb)
        except Exception as e:
            logger.debug(f"Row conversion failed: {e}")
            skipped_bad += 1

    if not products:
        logger.warning(
            f"No usable products. Skipped {skipped_no_emb} (no embedding), {skipped_bad} (parse error)"
        )
        return [], np.zeros((0, 1536), dtype="float32")

    emb_matrix = np.vstack(embeddings).astype("float32")
    logger.info(
        f"✓ Loaded {len(products)} products from Postgres "
        f"(skipped {skipped_no_emb} no-emb, {skipped_bad} bad). Emb shape={emb_matrix.shape}"
    )
    # Diagnostics about images
    with_img = sum(1 for p in products if p.get("image_url"))
    logger.info(f"  Products with image_url: {with_img}/{len(products)}")
    if with_img == 0:
        logger.warning(
            "  No image URLs found anywhere. Frontend will show color-block placeholders. "
            "Run inspect_db.py to find where images live in your schema."
        )
    return products, emb_matrix


# ============================================================================
# CLUSTER ASSIGNMENT (post-load enrichment)
# ============================================================================
def assign_clusters_to_products(
    products: List[dict], embeddings: np.ndarray, world_model: dict
):
    """For each product, assign nearest world-model cluster by embedding similarity."""
    if len(products) == 0:
        return
    cluster_centroids = []
    cluster_ids = []
    for c in world_model.get("clusters", []):
        centroid = np.array(c["centroid"], dtype="float32")
        n = np.linalg.norm(centroid)
        if n == 0:
            continue
        cluster_centroids.append(centroid / n)
        cluster_ids.append(c["cluster_id"])
    if not cluster_centroids:
        return

    centroid_matrix = np.vstack(cluster_centroids)
    # Embedding dim mismatch protection
    if embeddings.shape[1] != centroid_matrix.shape[1]:
        logger.warning(
            f"Embedding dim mismatch: products={embeddings.shape[1]}, world_model={centroid_matrix.shape[1]}. "
            f"Cannot assign clusters — products will be unclustered."
        )
        return

    sims = embeddings @ centroid_matrix.T
    best = sims.argmax(axis=1)
    second = np.argsort(-sims, axis=1)[:, 1] if sims.shape[1] > 1 else best

    for i, p in enumerate(products):
        primary = cluster_ids[best[i]]
        clusters = [primary]
        if sims.shape[1] > 1 and sims[i, second[i]] > 0.6 and cluster_ids[second[i]] != primary:
            clusters.append(cluster_ids[second[i]])
        p["world_model_links"]["aesthetic_clusters"] = clusters
        p["world_model_links"]["trend_velocity"] = float(
            world_model["clusters"][best[i]].get("trend_velocity", 0.5)
        )
        p["_archetype"] = primary
    logger.info(f"Assigned cluster labels to {len(products)} products via nearest-centroid")
