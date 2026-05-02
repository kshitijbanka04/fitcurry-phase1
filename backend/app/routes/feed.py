"""
Feed endpoints.
"""
from collections import Counter
from fastapi import APIRouter, Request, HTTPException, Query
from typing import Optional

from app.models.schemas import FeedResponse, FeedMetadata, OutfitCard, Product
from app.services import state as state_service
from app.services import retrieval as retrieval_service

router = APIRouter()


def _outfit_to_card(outfit: dict, catalog) -> OutfitCard:
    """Convert internal outfit dict to API OutfitCard."""
    constituent_previews = []
    for sku in outfit['constituent_skus'][:5]:
        p = catalog.product_by_sku.get(sku)
        if p:
            tags = p.get('tag_fingerprint') or {}
            garment_list = tags.get('garment') or []
            constituent_previews.append({
                "product_id": p['product_id'],
                "title": p['title'],
                "garment": garment_list[0] if garment_list else None,
                "color": tags.get('color_family') or [],
                "price_inr": p.get('price_inr', 0),
                "image_url": p.get('image_url'),
                "slot": tags.get('slot'),
            })
    
    primary_cluster = outfit['world_model_links']['aesthetic_clusters'][0]
    
    return OutfitCard(
        outfit_id=outfit['outfit_id'],
        title=outfit['title'],
        description=outfit['description'],
        aesthetic=outfit['tag_fingerprint'].get('aesthetic', []),
        occasion=outfit['tag_fingerprint'].get('occasion', []),
        total_price_inr=outfit['tag_fingerprint'].get('total_price_inr', 0),
        n_items=outfit['tag_fingerprint'].get('n_items', len(outfit['constituent_skus'])),
        cluster=primary_cluster,
        trend_velocity=outfit['world_model_links']['trend_velocity'],
        is_exploration=outfit.get('_is_exploration', False),
        image_url=outfit.get('image_url'),
        constituent_sku_previews=constituent_previews,
    )


@router.get("/feed", response_model=FeedResponse)
async def get_feed(
    request: Request,
    user_id: str = Query(...),
    anchor_id: Optional[str] = Query(None),
    k: int = Query(10, ge=1, le=20),
):
    """
    Main feed endpoint.
    - No anchor_id: strategy router dispatches based on user state confidence
    - With anchor_id: anchor mode (more like this outfit)
    """
    catalog = request.app.state.catalog
    world_model = request.app.state.world_model
    
    user_state = state_service.get_user(user_id)
    if user_state is None:
        raise HTTPException(404, f"user not found: {user_id} — call /session/start first")
    
    feed, strategy = retrieval_service.get_feed(
        user_state=user_state,
        world_model=world_model,
        outfits=catalog.outfits,
        outfit_faiss_index=catalog.outfit_faiss,
        outfit_ids=catalog.outfit_ids,
        outfit_by_id=catalog.outfit_by_id,
        anchor_id=anchor_id,
        k=k,
        apply_exploration_layer=(anchor_id is None),  # no exploration in anchor mode
    )
    
    cards = [_outfit_to_card(o, catalog) for o in feed]
    
    archetype_mix = Counter(c.cluster for c in cards)
    n_exploration = sum(1 for c in cards if c.is_exploration)
    
    return FeedResponse(
        cards=cards,
        feed_metadata=FeedMetadata(
            active_strategy=strategy,
            user_confidence=round(user_state.total_confidence, 3),
            exploration_share=round(n_exploration / max(1, len(cards)), 2),
            archetype_mix=dict(archetype_mix),
        ),
    )


@router.get("/outfits/{outfit_id}")
async def get_outfit(outfit_id: str, request: Request):
    """Get full outfit details including all SKU details."""
    catalog = request.app.state.catalog
    if outfit_id not in catalog.outfit_by_id:
        raise HTTPException(404, "outfit not found")
    
    outfit = catalog.outfit_by_id[outfit_id]
    skus_full = []
    for sku in outfit['constituent_skus']:
        p = catalog.product_by_sku.get(sku)
        if p:
            skus_full.append({
                "product_id": p['product_id'],
                "title": p['title'],
                "brand": p.get('brand'),
                "price_inr": p['price_inr'],
                "image_url": p.get('image_url'),
                "tag_fingerprint": p['tag_fingerprint'],
            })
    
    return {
        "outfit_id": outfit['outfit_id'],
        "title": outfit['title'],
        "description": outfit['description'],
        "aesthetic": outfit['tag_fingerprint'].get('aesthetic', []),
        "occasion": outfit['tag_fingerprint'].get('occasion', []),
        "color_family": outfit['tag_fingerprint'].get('color_family', []),
        "total_price_inr": outfit['tag_fingerprint'].get('total_price_inr', 0),
        "cluster": outfit['world_model_links']['aesthetic_clusters'][0],
        "trend_velocity": outfit['world_model_links']['trend_velocity'],
        "composition_source": outfit.get('composition_source', 'algorithmic'),
        "constituent_skus": skus_full,
        "image_url": outfit.get('image_url'),
    }


@router.get("/products/{product_id}")
async def get_product(product_id: str, request: Request):
    catalog = request.app.state.catalog
    if product_id not in catalog.product_by_sku:
        raise HTTPException(404, "product not found")
    
    p = catalog.product_by_sku[product_id]
    return {k: v for k, v in p.items() if not k.startswith('_')}
