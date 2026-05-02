"""
Catalog service — products + outfits, with AI-seeded outfits via world-model grounding.

Generates ~100 outfits on startup using the algorithmic composer, grounded in 
world model clusters. No human-in-the-loop for V1; all auto-approved for demo.
"""
import os
import json
import random
import time
import numpy as np
import faiss
from collections import defaultdict, Counter
from typing import List, Dict, Tuple, Optional
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

random.seed(42)
np.random.seed(42)


# Garment → outfit slot mapping
GARMENT_TO_SLOT = {
    "shirt":"top","blouse":"top","t-shirt":"top","tank-top":"top","camisole":"top",
    "kurta":"top","kurti":"top","tunic":"top","crochet-top":"top","peasant-blouse":"top",
    "halter-top":"top","mesh-tee":"top","oversized-tee":"top","sports-bra":"top","tank":"top",
    "performance-tee":"top","milkmaid-top":"top","ribbon-blouse":"top","puff-sleeve-blouse":"top",
    "bow-blouse":"top","button-down":"top","lace-cami":"top","bow-top":"top",
    "linen-shirt":"top","fringe-vest":"top","vest":"top","kaftan":"top","hoodie":"top",
    "trousers":"bottom","jeans":"bottom","trouser":"bottom","palazzo":"bottom","cargo-pants":"bottom",
    "wide-leg-pants":"bottom","wide-leg-jeans":"bottom","leggings":"bottom","bike-shorts":"bottom",
    "linen-pants":"bottom","skirt":"bottom","midi-skirt":"bottom","mini-skirt":"bottom",
    "low-rise-jeans":"bottom","pencil-skirt":"bottom","floral-skirt":"bottom","ruffle-skirt":"bottom",
    "maxi-skirt":"bottom","sharara":"bottom","flowy-skirt":"bottom",
    "dress":"dress","midi-dress":"dress","mini-dress":"dress","prairie-dress":"dress","sheath-dress":"dress",
    "bodycon-dress":"dress","gown":"dress","saree":"dress","lehenga":"dress","anarkali":"dress",
    "blazer":"outer","cardigan":"outer","trench":"outer","jacket":"outer","track-jacket":"outer","kimono":"outer",
    "crop-cardigan":"outer","sweater":"outer",
    "sneakers":"footwear","sandals":"footwear",
    "dupatta":"accessory","sun-hat":"accessory","beanie":"accessory","crossbody-bag":"accessory",
    "co-ord-set":"set","kurta-set":"set","jumpsuit":"set",
}


CLUSTER_PRODUCT_TEMPLATES = {
    "quiet_luxury": {
        "garment_options": ["blazer","trousers","shirt","cardigan","trench","midi-dress","wide-leg-pants","camisole","skirt","sneakers","sandals"],
        "title_modifiers": ["Tailored","Cashmere","Wool","Silk","Poplin","Ribbed","Refined","Classic"],
        "price_range": (2500, 8000),
        "color_options": [["beige"],["camel"],["ivory"],["navy"],["black"],["white"],["taupe"]],
    },
    "clean_girl": {
        "garment_options": ["t-shirt","jeans","tank-top","cardigan","midi-skirt","sweater","shirt","trouser","sneakers"],
        "title_modifiers": ["Essential","Slim","Crop","High-waist","Oversized","Cotton"],
        "price_range": (700, 2500),
        "color_options": [["white"],["black"],["beige"],["navy"],["grey"]],
    },
    "indo_fusion": {
        "garment_options": ["kurta","kurti","palazzo","tunic","co-ord-set","kurta-set","dupatta","jumpsuit","sandals"],
        "title_modifiers": ["Anarkali","Block-printed","Embroidered","Chikankari","A-line","Straight-cut"],
        "price_range": (1200, 5500),
        "color_options": [["mustard"],["maroon"],["teal"],["pink"],["ivory","gold"],["green"]],
    },
    "wedding_guest_india": {
        "garment_options": ["lehenga","saree","anarkali","gown","sharara","blouse","dupatta","sandals"],
        "title_modifiers": ["Bridal","Festive","Embellished","Sequinned","Banarasi","Zardozi","Designer"],
        "price_range": (3500, 15000),
        "color_options": [["maroon","gold"],["pink","silver"],["teal","gold"],["ivory","gold"],["red"]],
    },
    "y2k_revival": {
        "garment_options": ["mini-skirt","halter-top","crop-cardigan","low-rise-jeans","bodycon-dress","mesh-tee","cargo-pants","sneakers"],
        "title_modifiers": ["Low-rise","Halter","Cropped","Mesh","Butterfly","Glittery"],
        "price_range": (1100, 3500),
        "color_options": [["pink"],["lilac"],["silver"],["baby blue"],["red"],["white"]],
    },
    "streetwear": {
        "garment_options": ["hoodie","oversized-tee","cargo-pants","wide-leg-jeans","sneakers","track-jacket","beanie","crossbody-bag"],
        "title_modifiers": ["Oversized","Distressed","Acid-wash","Graphic","Chunky","Utility"],
        "price_range": (1100, 3800),
        "color_options": [["black"],["grey"],["white","black"],["olive"],["beige"]],
    },
    "coastal_grandmother": {
        "garment_options": ["linen-shirt","linen-pants","midi-dress","cardigan","sun-hat","sandals","flowy-skirt"],
        "title_modifiers": ["Linen","Breezy","Easy","Relaxed","Timeless","Soft"],
        "price_range": (1700, 4500),
        "color_options": [["white"],["beige"],["ivory"],["sage"],["sky-blue"]],
    },
    "cottagecore": {
        "garment_options": ["midi-dress","puff-sleeve-blouse","prairie-dress","floral-skirt","cardigan","bow-blouse","sandals"],
        "title_modifiers": ["Floral","Vintage","Puff-sleeve","Tiered","Ditsy","Romantic"],
        "price_range": (1500, 3800),
        "color_options": [["cream"],["sage"],["pink"],["lavender"],["rust"]],
    },
    "athleisure": {
        "garment_options": ["leggings","sports-bra","tank","track-jacket","bike-shorts","sneakers","performance-tee"],
        "title_modifiers": ["High-waist","Performance","Compression","Quick-dry","Seamless"],
        "price_range": (900, 3300),
        "color_options": [["black"],["white"],["grey"],["navy"],["sage"]],
    },
    "office_power": {
        "garment_options": ["blazer","trousers","shirt","pencil-skirt","sheath-dress","button-down","sneakers"],
        "title_modifiers": ["Tailored","Pinstripe","Corporate","Structured","Crisp","Pressed"],
        "price_range": (2200, 6500),
        "color_options": [["black"],["navy"],["grey"],["white"],["beige"]],
    },
    "festival_boho": {
        "garment_options": ["fringe-vest","crochet-top","kaftan","wide-leg-pants","kimono","peasant-blouse","maxi-skirt","sandals"],
        "title_modifiers": ["Fringe","Crochet","Embroidered","Beaded","Tasselled","Tie-dye"],
        "price_range": (1300, 4000),
        "color_options": [["rust"],["terracotta"],["cream"],["ochre"],["olive"]],
    },
    "soft_girl": {
        "garment_options": ["milkmaid-top","mini-dress","ribbon-blouse","ruffle-skirt","lace-cami","cardigan","bow-top","sandals"],
        "title_modifiers": ["Pastel","Ribbon-tied","Lace-trim","Ruffled","Cherry-print","Sweet"],
        "price_range": (900, 3000),
        "color_options": [["pink"],["lilac"],["cream"],["white"]],
    },
}


# ============================================================================
# Catalog generation
# ============================================================================

def generate_synthetic_catalog(world_model: dict, n_total: int = 5000) -> Tuple[List[dict], np.ndarray]:
    """Generate 5000 SKUs distributed across world model clusters."""
    products = []
    embeddings_joint = []
    
    n_clusters = len(world_model['clusters'])
    products_per_cluster = n_total // n_clusters
    sku_counter = 100000
    
    for cluster in world_model['clusters']:
        cluster_id = cluster['cluster_id']
        template = CLUSTER_PRODUCT_TEMPLATES.get(cluster_id)
        if template is None:
            continue
        
        cluster_centroid = np.array(cluster['centroid'], dtype='float32')
        
        for _ in range(products_per_cluster):
            garment = random.choice(template['garment_options'])
            modifier = random.choice(template['title_modifiers'])
            color = random.choice(template['color_options'])
            price = random.randint(*template['price_range'])
            
            if price < 1500:
                pb = "low"
            elif price < 3500:
                pb = "mid"
            else:
                pb = "high"
            
            slot = GARMENT_TO_SLOT.get(garment, "top")
            
            product = {
                "product_id": f"sku_{sku_counter}",
                "title": f"{modifier} {garment.replace('-', ' ')}",
                "brand": f"Brand_{(sku_counter % 50) + 1}",
                "price_inr": price,
                "raw_attributes": {
                    "color": ', '.join(color),
                    "size_options": ["XS","S","M","L","XL"],
                },
                "tag_fingerprint": {
                    "garment": [garment],
                    "slot": slot,
                    "aesthetic": cluster['characteristic_tags'].get('vibe', []),
                    "occasion": cluster['characteristic_tags'].get('occasion', []),
                    "color_family": color,
                    "fit": ["regular"],
                    "season": cluster['characteristic_tags'].get('season', ['all-season']),
                    "price_band": pb,
                    "vocabulary": cluster['vocabulary'][:3],
                },
                "tag_confidence": {
                    "garment": round(np.random.uniform(0.92, 0.99), 2),
                    "aesthetic": round(np.random.uniform(0.78, 0.95), 2),
                    "occasion": round(np.random.uniform(0.72, 0.92), 2),
                },
                "world_model_links": {
                    "aesthetic_clusters": [cluster_id],
                    "trend_velocity": cluster['trend_velocity'],
                },
                "popularity": {
                    "saves_30d": int(np.random.randint(10, 1500)),
                    "purchases_30d": int(np.random.randint(0, 100)),
                },
                "image_url": _placeholder_image(slot, color[0]),
                "_archetype": cluster_id,
            }
            products.append(product)
            
            noise = np.random.normal(0, 0.06, len(cluster_centroid)).astype('float32')
            emb = cluster_centroid + noise
            emb /= np.linalg.norm(emb)
            embeddings_joint.append(emb)
            
            sku_counter += 1
    
    return products, np.vstack(embeddings_joint)


def _placeholder_image(slot: str, color: str) -> str:
    """Generate a placeholder image URL — visual stand-in until real catalog hookup."""
    color_to_hex = {
        "beige": "D4C4A0", "camel": "C19A6B", "ivory": "FFFFF0", "navy": "1F2D4D",
        "black": "1A1A1A", "white": "FFFFFF", "taupe": "8B7E74",
        "grey": "8C8C8C", "mustard": "C5942A", "maroon": "6B0000",
        "teal": "1F5C5C", "pink": "FFB6C1", "lilac": "C8A2C8",
        "silver": "C0C0C0", "baby blue": "A4C2E0", "red": "B91C1C",
        "olive": "6B8E23", "rust": "B7410E", "terracotta": "CC4E1E",
        "cream": "F5E6D3", "sage": "B2C5A0", "sky-blue": "87CEEB",
        "lavender": "E6E6FA", "ochre": "CC7722", "gold": "D4A017",
    }
    hex_color = color_to_hex.get(color.lower().strip(), "888888")
    label = slot.replace('_', '+').upper()
    return f"https://placehold.co/600x800/{hex_color}/FFFFFF?text={label}"


# ============================================================================
# Outfit composition (algorithmic + AI grounding)
# ============================================================================

OUTFIT_SCHEMAS = [
    ["top", "bottom", "footwear"],
    ["top", "bottom", "footwear", "outer"],
    ["top", "bottom", "footwear", "accessory"],
    ["dress", "footwear"],
    ["dress", "footwear", "accessory"],
    ["dress", "footwear", "outer"],
    ["set", "footwear"],
    ["set", "footwear", "accessory"],
]


def find_skus_by_slot_in_cluster(cluster_id: str, slot: str, products: List[dict]):
    return [
        p for p in products
        if cluster_id in p['world_model_links']['aesthetic_clusters']
        and p['tag_fingerprint'].get('slot') == slot
    ]


def find_skus_by_slot_anywhere(slot: str, products: List[dict]):
    return [p for p in products if p['tag_fingerprint'].get('slot') == slot]


def compose_outfit(skus: List[dict], primary_cluster: dict, outfit_id: str,
                   sku_to_idx: Dict[str, int], prod_emb_joint: np.ndarray,
                   source: str = "algorithmic") -> dict:
    """Build an outfit object from a list of SKUs."""
    cluster_id = primary_cluster['cluster_id']
    
    indices = [sku_to_idx[s['product_id']] for s in skus if s['product_id'] in sku_to_idx]
    if not indices:
        return None
    
    embeddings = prod_emb_joint[indices]
    outfit_emb = embeddings.mean(axis=0)
    outfit_emb /= np.linalg.norm(outfit_emb)
    
    aesthetic = list(set(t for s in skus for t in s['tag_fingerprint'].get('aesthetic', [])))
    occasion = list(set(t for s in skus for t in s['tag_fingerprint'].get('occasion', [])))
    color_family = list(set(c for s in skus for c in s['tag_fingerprint'].get('color_family', [])))
    season = list(set(s_ for sk in skus for s_ in sk['tag_fingerprint'].get('season', [])))
    
    total_price = sum(s['price_inr'] for s in skus)
    avg_price = total_price / len(skus)
    if avg_price < 1500:
        pb = "low"
    elif avg_price < 3500:
        pb = "mid"
    else:
        pb = "high"
    
    title_garment = max(
        skus, 
        key=lambda s: 1 if s['tag_fingerprint'].get('slot') in ('dress', 'set', 'top') else 0
    )
    garment_list = title_garment['tag_fingerprint'].get('garment') or []
    garment_word = (garment_list[0] if garment_list else title_garment['tag_fingerprint'].get('slot', 'piece'))
    title = f"{primary_cluster['label']} — {str(garment_word).replace('-', ' ').title()} look"
    
    description = f"A {primary_cluster['label']} look featuring " + \
                  ", ".join(s['title'] for s in skus[:3]) + \
                  ("..." if len(skus) > 3 else ".")
    
    return {
        "outfit_id": outfit_id,
        "title": title,
        "description": description,
        "constituent_skus": [s['product_id'] for s in skus],
        "tag_fingerprint": {
            "aesthetic": aesthetic,
            "occasion": occasion,
            "color_family": color_family,
            "season": season,
            "price_band": pb,
            "total_price_inr": total_price,
            "n_items": len(skus),
        },
        "embedding_joint": outfit_emb.tolist(),
        "world_model_links": {
            "aesthetic_clusters": [cluster_id],
            "trend_velocity": primary_cluster['trend_velocity'],
        },
        "composition_source": source,
        "approved": True,
        "popularity": {
            "saves_30d": int(np.random.randint(20, 800)),
            "purchases_30d": int(np.random.randint(0, 50)),
        },
        "_archetype": cluster_id,
    }


def compose_outfit_algorithmic(anchor_sku: str, products: List[dict], product_by_sku: dict,
                               sku_to_idx: dict, prod_emb_joint: np.ndarray, world_model: dict,
                               cluster_by_id: dict) -> Optional[dict]:
    """V1.5 algorithmic composer: anchor + slot-filling with compatibility scoring."""
    anchor = product_by_sku[anchor_sku]
    anchor_slot = anchor['tag_fingerprint'].get('slot')
    anchor_idx = sku_to_idx[anchor_sku]
    anchor_emb = prod_emb_joint[anchor_idx]
    
    if anchor_slot in ('dress', 'set'):
        slots_needed = ['footwear', 'accessory']
    elif anchor_slot == 'top':
        slots_needed = ['bottom', 'footwear']
    else:
        return None
    
    target_cluster_id = anchor['world_model_links']['aesthetic_clusters'][0]
    target_cluster = cluster_by_id[target_cluster_id]
    
    skus_in_outfit = [anchor]
    coherence_scores = []
    
    for slot in slots_needed:
        candidates = find_skus_by_slot_in_cluster(target_cluster_id, slot, products)
        if not candidates:
            candidates = find_skus_by_slot_anywhere(slot, products)
        if not candidates:
            continue
        
        scored = []
        for cand in candidates:
            cand_idx = sku_to_idx.get(cand['product_id'])
            if cand_idx is None:
                continue
            cand_emb = prod_emb_joint[cand_idx]
            
            sim_to_anchor = float(np.dot(cand_emb, anchor_emb))
            
            anchor_occ = set(anchor['tag_fingerprint'].get('occasion', []))
            cand_occ = set(cand['tag_fingerprint'].get('occasion', []))
            occ_match = len(anchor_occ & cand_occ) / max(1, len(anchor_occ | cand_occ))
            
            anchor_pb = anchor['tag_fingerprint']['price_band']
            cand_pb = cand['tag_fingerprint']['price_band']
            pb_order = {"low": 0, "mid": 1, "high": 2}
            pb_distance = abs(pb_order.get(anchor_pb, 1) - pb_order.get(cand_pb, 1))
            pb_penalty = pb_distance * 0.15
            
            anchor_colors = set(anchor['tag_fingerprint'].get('color_family', []))
            cand_colors = set(cand['tag_fingerprint'].get('color_family', []))
            color_bonus = 0.1 if anchor_colors & cand_colors else 0.0
            
            score = sim_to_anchor + 0.2 * occ_match - pb_penalty + color_bonus
            scored.append((cand, score))
        
        if not scored:
            continue
        
        scored.sort(key=lambda x: -x[1])
        best_cand, best_score = scored[0]
        skus_in_outfit.append(best_cand)
        coherence_scores.append(best_score)
    
    if len(skus_in_outfit) < 2:
        return None
    
    final_score = float(np.mean(coherence_scores)) if coherence_scores else 0.0
    
    anchor_short = anchor_sku.split('_')[1] if '_' in anchor_sku else anchor_sku.replace('-', '')[:8]
    outfit_id = f"outfit_algo_{int(time.time() * 1e6) % 1000000}_{anchor_short}"
    outfit = compose_outfit(
        skus_in_outfit, target_cluster, outfit_id,
        sku_to_idx, prod_emb_joint, source="algorithmic"
    )
    if outfit:
        outfit['coherence_score'] = round(final_score, 3)
    
    return outfit


def seed_ai_outfits(products: List[dict], product_by_sku: dict, sku_to_idx: dict,
                    prod_emb_joint: np.ndarray, world_model: dict,
                    n_per_cluster: int = 9) -> List[dict]:
    """
    Generate ~100 outfits algorithmically grounded in world model clusters.
    
    For each cluster: pick top-popularity anchor SKUs, run the composer,
    keep outfits with coherence_score > threshold.
    """
    cluster_by_id = {c['cluster_id']: c for c in world_model['clusters']}
    
    outfits = []
    used_sku_combos = set()  # avoid duplicate outfits
    
    for cluster in world_model['clusters']:
        cluster_id = cluster['cluster_id']
        
        # Anchor candidates: top, dress, set in this cluster, sorted by popularity
        anchor_candidates = [
            p for p in products
            if cluster_id in p['world_model_links']['aesthetic_clusters']
            and p['tag_fingerprint'].get('slot') in ('top', 'dress', 'set')
        ]
        anchor_candidates.sort(key=lambda p: -p['popularity']['saves_30d'])
        
        added_this_cluster = 0
        for anchor in anchor_candidates:
            if added_this_cluster >= n_per_cluster:
                break
            
            outfit = compose_outfit_algorithmic(
                anchor['product_id'], products, product_by_sku,
                sku_to_idx, prod_emb_joint, world_model, cluster_by_id
            )
            if outfit is None:
                continue
            if outfit.get('coherence_score', 0) < 0.3:
                continue
            
            combo_key = tuple(sorted(outfit['constituent_skus']))
            if combo_key in used_sku_combos:
                continue
            used_sku_combos.add(combo_key)
            
            outfits.append(outfit)
            added_this_cluster += 1
    
    logger.info(f"AI-seeded {len(outfits)} outfits across {len(world_model['clusters'])} clusters")
    return outfits


# ============================================================================
# Build catalog + index — called once at startup
# ============================================================================

class Catalog:
    """Holds the live catalog state — products, outfits, FAISS indexes.
    
    Source preference order:
    1. Supabase (if USE_SUPABASE=true and connection succeeds)
    2. Synthetic fallback (always works)
    """
    def __init__(self, world_model: dict, n_skus: int = 5000):
        logger.info("Initialising catalog...")
        self.world_model = world_model
        self.cluster_by_id = {c['cluster_id']: c for c in world_model['clusters']}
        self.source = "synthetic"  # will flip to 'supabase' if load succeeds
        
        # Try direct Postgres first if configured
        use_db = os.environ.get("USE_SUPABASE", "false").lower() == "true" or \
                 bool(os.environ.get("SUPABASE_DB_URL")) or \
                 bool(os.environ.get("DB_HOST"))
        loaded_from_db = False
        
        if use_db:
            try:
                from . import db_loader
                conn = db_loader.get_pg_connection()
                if conn is not None:
                    products, prod_emb = db_loader.load_products_from_pg(
                        conn,
                        limit=int(os.environ.get("DB_PRODUCTS_LIMIT", "5000")),
                        products_table=os.environ.get("DB_PRODUCTS_TABLE", "product_table"),
                        embeddings_table=os.environ.get("DB_EMBEDDINGS_TABLE", "fashion_product_spandey"),
                    )
                    conn.close()
                    if len(products) >= 50:
                        db_loader.assign_clusters_to_products(products, prod_emb, world_model)
                        self.products = products
                        self.prod_emb_joint = prod_emb
                        loaded_from_db = True
                        self.source = "postgres"
                        logger.info(f"✓ Catalog from Postgres: {len(products)} products")
                    else:
                        logger.warning(
                            f"Postgres returned only {len(products)} products — "
                            "falling back to synthetic"
                        )
            except Exception as e:
                logger.warning(f"DB load failed: {e} — falling back to synthetic")
        
        if not loaded_from_db:
            logger.info(f"Building synthetic catalog with {n_skus} SKUs...")
            self.products, self.prod_emb_joint = generate_synthetic_catalog(world_model, n_skus)
        
        self.product_by_sku = {p['product_id']: p for p in self.products}
        self.sku_index = [p['product_id'] for p in self.products]
        self.sku_to_idx = {sku: i for i, sku in enumerate(self.sku_index)}
        
        # Product FAISS
        self.product_faiss = faiss.IndexFlatIP(self.prod_emb_joint.shape[1])
        self.product_faiss.add(self.prod_emb_joint.astype('float32'))
        
        # Outfits — killa-be schema has no outfits table; we always seed algorithmically
        # against whatever catalog (real or synthetic) we just loaded.
        logger.info("Seeding outfits via algorithmic composer...")
        self.outfits = seed_ai_outfits(
            self.products, self.product_by_sku, self.sku_to_idx,
            self.prod_emb_joint, self.world_model, n_per_cluster=9
        )
        self.outfit_by_id = {o['outfit_id']: o for o in self.outfits}
        self.outfit_ids = [o['outfit_id'] for o in self.outfits]
        
        # Outfit FAISS
        if self.outfits:
            outfit_embeddings = np.vstack([
                np.array(o['embedding_joint']) for o in self.outfits
            ]).astype('float32')
            self.outfit_faiss = faiss.IndexFlatIP(outfit_embeddings.shape[1])
            self.outfit_faiss.add(outfit_embeddings)
        else:
            self.outfit_faiss = None
        
        logger.info(
            f"Catalog ready (source={self.source}): "
            f"{len(self.products)} products, {len(self.outfits)} outfits"
        )
