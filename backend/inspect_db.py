"""
Inspect the killa-be Postgres database — figure out the actual shape of:
  - product_table
  - fashion_product_spandey  (the embeddings table)
  - brand_table
  - any related tables

Uses direct psycopg2 (same stack as db_connection.py).

Run from /backend:

    python inspect_db.py

Outputs:
  - Console summary (column names + types + sample previews)
  - inspect_output.json  (full dump for sharing)
"""
import os
import json
import sys
from pathlib import Path

# Load .env
try:
    from dotenv import load_dotenv
    env_path = Path(__file__).resolve().parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)
        print(f"Loaded .env from {env_path}\n")
except ImportError:
    print("Note: install python-dotenv to use .env files\n")

import psycopg2
from psycopg2.extras import RealDictCursor


def get_conn():
    """Connect using the same env vars as db_connection.py expects, OR the URL form."""
    db_url = os.environ.get("SUPABASE_DB_URL") or os.environ.get("DATABASE_URL")
    if db_url:
        return psycopg2.connect(db_url)
    return psycopg2.connect(
        host=os.environ.get("DB_HOST"),
        user=os.environ.get("DB_USER", "postgres"),
        password=os.environ.get("DB_PASSWORD"),
        database=os.environ.get("DB_NAME", "postgres"),
        port=int(os.environ.get("DB_PORT", "5432")),
    )


def list_columns(cur, table_name):
    """Get column metadata from information_schema."""
    cur.execute(
        """
        SELECT column_name, data_type, udt_name, is_nullable, column_default
        FROM information_schema.columns
        WHERE table_name = %s
        ORDER BY ordinal_position
        """,
        (table_name,),
    )
    return cur.fetchall()


def count_rows(cur, table_name):
    cur.execute(f"SELECT COUNT(*) AS n FROM {table_name}")
    return cur.fetchone()["n"]


def sample_rows(cur, table_name, limit=2):
    cur.execute(f"SELECT * FROM {table_name} LIMIT {int(limit)}")
    return cur.fetchall()


def inspect_table(cur, table_name):
    info = {"table": table_name, "exists": False}
    try:
        cols = list_columns(cur, table_name)
        if not cols:
            return {"table": table_name, "exists": False, "reason": "not in information_schema"}
        info["exists"] = True
        info["columns"] = [dict(c) for c in cols]
        try:
            info["row_count"] = count_rows(cur, table_name)
        except Exception as e:
            info["row_count"] = f"error: {e}"
        try:
            samples = sample_rows(cur, table_name, limit=2)
            # Truncate any huge fields (like embeddings) so JSON stays readable
            cleaned = []
            for row in samples:
                row_dict = dict(row)
                for k, v in row_dict.items():
                    if isinstance(v, list) and len(v) > 10:
                        row_dict[k] = f"<array len={len(v)}: [{v[0]:.4f}, {v[1]:.4f}, ..., {v[-1]:.4f}]>"
                    elif isinstance(v, str) and len(v) > 200:
                        row_dict[k] = v[:200] + "..."
                cleaned.append(row_dict)
            info["sample_rows"] = cleaned
        except Exception as e:
            info["sample_rows"] = f"error: {e}"
    except psycopg2.errors.UndefinedTable:
        info["reason"] = "table does not exist"
    except Exception as e:
        info["reason"] = f"error: {e}"
    return info


def find_join_strategy(cur):
    """
    Figure out how product_table joins to fashion_product_spandey.
    Common patterns:
      - both have 'productId' UUID
      - or 'product_id' / 'id'
    """
    pt_cols = {c["column_name"] for c in list_columns(cur, "product_table")}
    fps_cols = {c["column_name"] for c in list_columns(cur, "fashion_product_spandey")}

    common = pt_cols & fps_cols
    join_cols = []
    for candidate in ["productid", "productId", "product_id", "id", "uuid"]:
        if candidate.lower() in {c.lower() for c in common}:
            join_cols.append(candidate)

    return {
        "product_table_columns": sorted(pt_cols),
        "fashion_product_spandey_columns": sorted(fps_cols),
        "common_columns": sorted(common),
        "likely_join_columns": join_cols,
    }


def main():
    try:
        conn = get_conn()
    except Exception as e:
        print(f"❌ Could not connect: {e}")
        print("\nMake sure your .env contains SUPABASE_DB_URL or DB_HOST/DB_USER/DB_PASSWORD/DB_NAME")
        sys.exit(1)

    cur = conn.cursor(cursor_factory=RealDictCursor)

    tables_to_check = [
        "product_table",
        "fashion_product",            # has productImageUrl per user
        "fashion_product_spandey",    # has tag embeddings
        "brand_table",
    ]

    results = {"tables": {}, "join_analysis": None}

    for t in tables_to_check:
        print(f"\n{'='*70}\n  {t}\n{'='*70}")
        info = inspect_table(cur, t)
        results["tables"][t] = info
        if not info.get("exists"):
            print(f"  ❌ {info.get('reason', 'not present')}")
            continue
        print(f"  ✓ exists, rows={info.get('row_count')}")
        print(f"\n  COLUMNS:")
        for c in info["columns"]:
            udt = c.get("udt_name", "")
            print(f"    - {c['column_name']:<25} {c['data_type']:<20} (udt: {udt})")
        if info.get("sample_rows"):
            print(f"\n  SAMPLE ROW (truncated):")
            sample = info["sample_rows"][0] if isinstance(info["sample_rows"], list) and info["sample_rows"] else None
            if sample:
                for k, v in sample.items():
                    preview = str(v)[:120]
                    print(f"    {k:<25} → {preview}")

    # Join strategy
    if (
        results["tables"]["product_table"].get("exists")
        and results["tables"]["fashion_product_spandey"].get("exists")
    ):
        print(f"\n{'='*70}\n  JOIN ANALYSIS\n{'='*70}")
        join = find_join_strategy(cur)
        results["join_analysis"] = join
        print(f"  Common columns: {join['common_columns']}")
        print(f"  Likely join cols: {join['likely_join_columns']}")

    # Look for image fields specifically
    print(f"\n{'='*70}\n  IMAGE-RELATED FIELDS\n{'='*70}")
    image_findings = {}
    for t, info in results["tables"].items():
        if not info.get("exists"):
            continue
        # Direct columns
        img_cols = [
            c["column_name"] for c in info["columns"]
            if any(kw in c["column_name"].lower() for kw in ["image", "img", "photo", "picture", "thumbnail"])
        ]
        if img_cols:
            print(f"  {t}: direct columns: {img_cols}")
            image_findings[t] = {"direct_columns": img_cols}
        # Inside metadata JSONB
        if any(c["column_name"] == "metadata" and c["data_type"] == "jsonb" for c in info["columns"]):
            try:
                cur.execute(f"SELECT metadata FROM {t} WHERE metadata IS NOT NULL LIMIT 1")
                row = cur.fetchone()
                if row and row["metadata"]:
                    md = row["metadata"]
                    image_keys = [k for k in md.keys() if any(kw in k.lower() for kw in ["image", "img", "photo", "picture", "thumbnail"])]
                    if image_keys:
                        print(f"  {t}.metadata JSONB has image keys: {image_keys}")
                        print(f"    sample: {md.get(image_keys[0])}")
                        image_findings.setdefault(t, {})["metadata_keys"] = image_keys
                        image_findings[t]["metadata_sample"] = {k: str(md.get(k))[:120] for k in image_keys}
            except Exception as e:
                print(f"  Could not probe {t}.metadata: {e}")

    results["image_findings"] = image_findings

    # Sample tags JSONB shape
    print(f"\n{'='*70}\n  TAGS JSONB STRUCTURE (product_table)\n{'='*70}")
    try:
        cur.execute("SELECT tags FROM product_table WHERE tags IS NOT NULL LIMIT 3")
        rows = cur.fetchall()
        tag_keys = set()
        for r in rows:
            if r["tags"]:
                tag_keys.update(r["tags"].keys() if isinstance(r["tags"], dict) else [])
        print(f"  Top-level keys observed: {sorted(tag_keys)}")
        if rows and rows[0]["tags"]:
            print(f"  Sample tags object (first row):")
            for k, v in (rows[0]["tags"] or {}).items():
                preview = str(v)[:80]
                print(f"    {k}: {preview}")
        results["product_tags_keys"] = sorted(tag_keys)
        results["product_tags_sample"] = rows[0]["tags"] if rows else None
    except Exception as e:
        print(f"  Could not probe tags: {e}")

    cur.close()
    conn.close()

    # Persist
    with open("inspect_output.json", "w") as f:
        json.dump(results, f, indent=2, default=str)
    print(f"\n\n✓ Detailed output saved to inspect_output.json")
    print(f"  Paste this back to update the loader if column names don't match defaults.\n")


if __name__ == "__main__":
    main()
