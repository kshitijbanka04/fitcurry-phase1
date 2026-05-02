"""
Refine endpoint — exposes user-state breakdown.

GET /refine/{user_id} returns the structured breakdown.
POST /refine accepts adjustments (add/remove aesthetic tags, set price ceiling, etc.)
"""
from fastapi import APIRouter, Request, HTTPException
from collections import Counter

from app.models.schemas import StateBreakdown, RefineRequest
from app.services import state as state_service

router = APIRouter()


@router.get("/refine/{user_id}", response_model=StateBreakdown)
async def get_refine(user_id: str, request: Request):
    """Return the user's state breakdown for the debug/refinement panel."""
    user_state = state_service.get_user(user_id)
    if user_state is None:
        raise HTTPException(404, f"user not found")
    
    world_model = request.app.state.world_model
    catalog = request.app.state.catalog
    
    # Top clusters by engagement + emerging tag overlap
    top_clusters = []
    for cluster in world_model['clusters']:
        cluster_id = cluster['cluster_id']
        engagement = user_state.cluster_engagement.get(cluster_id, 0)
        # Tag overlap with emerging_prior
        tag_overlap = 0
        for field in ['aesthetic', 'occasion']:
            for tag in cluster['characteristic_tags'].get(field, []):
                tag_overlap += user_state.emerging_prior['tag_distribution'].get(field, {}).get(tag, 0)
        top_clusters.append({
            "cluster_id": cluster_id,
            "label": cluster['label'],
            "engagement_count": engagement,
            "tag_overlap_score": round(tag_overlap, 3),
        })
    top_clusters.sort(key=lambda c: -(c['engagement_count'] + c['tag_overlap_score']))
    top_clusters = top_clusters[:5]
    
    # Summarise priors (avoid sending full centroid arrays)
    def summarise_prior(prior_dict, include_keys):
        out = {}
        for k in include_keys:
            v = prior_dict.get(k)
            if isinstance(v, dict) and v and not isinstance(v, type(prior_dict)):
                out[k] = {
                    field: dict(sorted(d.items(), key=lambda x: -x[1])[:5])
                    for field, d in v.items()
                    if d and not callable(d)
                }
            elif not callable(v):
                out[k] = v
        return out
    
    return StateBreakdown(
        user_id=user_id,
        total_confidence=round(user_state.total_confidence, 3),
        active_strategy=user_state.active_strategy,
        hard_prior={
            "confidence": round(user_state.hard_prior['confidence'], 3),
            "context": user_state.hard_prior['context'],
            "top_tags": {
                field: dict(sorted(d.items(), key=lambda x: -x[1])[:5])
                for field, d in user_state.hard_prior['tag_distribution'].items()
                if d
            },
            "exclusions": user_state.hard_prior.get('exclusions', []),
        },
        declared_prior={
            "confidence": round(user_state.declared_prior['confidence'], 3),
            "top_tags": {
                field: dict(sorted(d.items(), key=lambda x: -x[1])[:5])
                for field, d in user_state.declared_prior['tag_distribution'].items()
                if d
            },
            "exclusions": user_state.declared_prior.get('exclusions', []),
            "active_constraints": user_state.declared_prior.get('active_constraints', {}),
        },
        emerging_prior_summary={
            "confidence": round(user_state.emerging_prior['confidence'], 3),
            "event_count": user_state.emerging_prior['event_count'],
            "has_centroid": user_state.emerging_prior['user_centroid_pos'] is not None,
            "has_outfit_centroid": user_state.emerging_prior.get('outfit_centroid') is not None,
            "top_tags": {
                field: dict(sorted(d.items(), key=lambda x: -x[1])[:5])
                for field, d in user_state.emerging_prior['tag_distribution'].items()
                if d
            },
            "rejected_tags": {
                field: dict(sorted(d.items(), key=lambda x: -x[1])[:3])
                for field, d in user_state.emerging_prior.get('rejected_tags', {}).items()
                if d
            },
        },
        top_clusters=top_clusters,
        saved_outfit_count=len(user_state.saved_outfits),
        saved_sku_count=len(user_state.saved_skus),
        dismissed_count=len(user_state.dismissed_skus),
    )


@router.get("/saved/{user_id}")
async def get_saved(user_id: str, request: Request):
    """Return the user's saved outfits as renderable cards + saved skus list.

    Used by the /saved page on the frontend. Saves live in process memory
    (in user_state) — they persist for the life of the backend.
    """
    user_state = state_service.get_user(user_id)
    if user_state is None:
        raise HTTPException(404, "user not found")

    catalog = request.app.state.catalog

    saved_cards = []
    for oid in user_state.saved_outfits:
        outfit = catalog.outfit_by_id.get(oid)
        if not outfit:
            continue
        previews = []
        for sku_id in outfit['constituent_skus'][:5]:
            p = catalog.product_by_sku.get(sku_id)
            if not p:
                continue
            tags = p.get('tag_fingerprint') or {}
            previews.append({
                "product_id": p['product_id'],
                "title": p['title'],
                "slot": tags.get('slot'),
                "price_inr": p.get('price_inr', 0),
                "image_url": p.get('image_url'),
                "color": tags.get('color_family') or [],
            })
        saved_cards.append({
            "outfit_id": outfit['outfit_id'],
            "title": outfit['title'],
            "description": outfit.get('description', ''),
            "aesthetic": outfit['tag_fingerprint'].get('aesthetic', []),
            "occasion": outfit['tag_fingerprint'].get('occasion', []),
            "total_price_inr": outfit['tag_fingerprint'].get('total_price_inr', 0),
            "n_items": outfit['tag_fingerprint'].get('n_items', len(outfit['constituent_skus'])),
            "cluster": outfit['world_model_links']['aesthetic_clusters'][0],
            "trend_velocity": outfit['world_model_links']['trend_velocity'],
            "constituent_sku_previews": previews,
        })

    saved_skus = []
    for sku_id in user_state.saved_skus:
        p = catalog.product_by_sku.get(sku_id)
        if not p:
            continue
        saved_skus.append({
            "product_id": p['product_id'],
            "title": p['title'],
            "brand": p.get('brand'),
            "price_inr": p.get('price_inr', 0),
            "image_url": p.get('image_url'),
        })

    return {
        "user_id": user_id,
        "saved_outfits": saved_cards,
        "saved_skus": saved_skus,
    }


@router.post("/refine")
async def post_refine(req: RefineRequest, request: Request):
    """Apply user-provided adjustments to declared prior."""
    user_state = state_service.get_user(req.user_id)
    if user_state is None:
        raise HTTPException(404, f"user not found")
    
    adjust = req.adjust
    
    if 'add_aesthetic' in adjust:
        for tag in adjust['add_aesthetic']:
            user_state.declared_prior['tag_distribution']['aesthetic'][tag] += 1.0
        user_state.declared_prior['confidence'] = min(0.85, user_state.declared_prior['confidence'] + 0.2)
    
    if 'remove_aesthetic' in adjust:
        for tag in adjust['remove_aesthetic']:
            user_state.declared_prior['tag_distribution']['aesthetic'].pop(tag, None)
            if tag not in user_state.declared_prior['exclusions']:
                user_state.declared_prior['exclusions'].append(tag)
    
    if 'set_price_max' in adjust:
        user_state.declared_prior['active_constraints']['price_band_max'] = adjust['set_price_max']
    
    if 'add_exclusion' in adjust:
        for tag in adjust['add_exclusion']:
            if tag not in user_state.declared_prior['exclusions']:
                user_state.declared_prior['exclusions'].append(tag)
    
    return {
        "accepted": True,
        "new_total_confidence": round(user_state.total_confidence, 3),
        "new_active_strategy": user_state.active_strategy,
    }
