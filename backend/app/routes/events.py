"""
Events endpoint — accepts user interaction events, updates user state.
"""
from fastapi import APIRouter, Request, HTTPException

from app.models.schemas import EventRequest, EventResponse
from app.services import state as state_service

router = APIRouter()


@router.post("/events", response_model=EventResponse)
async def post_event(req: EventRequest, request: Request):
    """
    Process an interaction event.
    Updates emerging_prior centroids + tag distribution + counts.
    """
    catalog = request.app.state.catalog
    
    user_state = state_service.get_user(req.user_id)
    if user_state is None:
        raise HTTPException(404, f"user not found")
    
    # For V1 we route everything through outfit-level events
    if req.target_type == "outfit":
        if req.target_id not in catalog.outfit_by_id:
            raise HTTPException(404, "outfit not found")
        
        try:
            state_service.emit_outfit_event(
                user_state=user_state,
                event_type=req.event_type,
                outfit_id=req.target_id,
                outfit_by_id=catalog.outfit_by_id,
                sku_to_idx=catalog.sku_to_idx,
                prod_emb_joint=catalog.prod_emb_joint,
                product_by_sku=catalog.product_by_sku,
            )
        except ValueError as e:
            raise HTTPException(400, str(e))
    elif req.target_type == "sku":
        # SKU-level events: lightweight signal only (no centroid update for V1 simplicity)
        # Frontend should prefer outfit-level events when possible
        if req.event_type == "save_sku":
            user_state.saved_skus.add(req.target_id)
        elif req.event_type == "dismiss_sku":
            user_state.dismissed_skus.add(req.target_id)
        user_state.emerging_prior['event_count'] += 1
        n = user_state.emerging_prior['event_count']
        import math
        user_state.emerging_prior['confidence'] = min(0.85, math.log(1 + n) / math.log(50))
    else:
        raise HTTPException(400, f"unknown target_type: {req.target_type}")
    
    return EventResponse(
        accepted=True,
        new_event_count=user_state.emerging_prior['event_count'],
        new_total_confidence=round(user_state.total_confidence, 3),
        new_active_strategy=user_state.active_strategy,
    )
