"""
Chat endpoint — parses user intent and returns top matching outfit as an anchor candidate.

The chat surface is functionally a feed — typing "minimalist black blazer" produces an 
intent, which is used to retrieve a top outfit, which becomes the anchor for "more like this."
"""
from fastapi import APIRouter, Request, HTTPException

from app.models.schemas import ChatMessage, ChatResponse, ParsedIntent, OutfitCard
from app.services import state as state_service
from app.services import retrieval as retrieval_service
from app.services import chat as chat_service
from app.routes.feed import _outfit_to_card

router = APIRouter()


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatMessage, request: Request):
    """
    Parse a chat message into structured intent, apply it to user state,
    return the top outfit + a suggested anchor_id so the frontend can offer 'more like this'.
    """
    catalog = request.app.state.catalog
    world_model = request.app.state.world_model
    
    user_state = state_service.get_user(req.user_id)
    if user_state is None:
        raise HTTPException(404, f"user not found — call /session/start first")
    
    # Parse intent
    intent = chat_service.parse_intent(req.message, world_model)
    
    # Apply to declared prior
    state_service.apply_chat_intent(user_state, intent)
    
    # If frontend gave us page context, use focused outfit as soft anchor
    # This lets chat queries like "make this cheaper" or "more like this but for work"
    # actually leverage what the user is looking at.
    anchor_id = None
    if req.page_context and req.page_context.focused_outfit_id:
        if req.page_context.focused_outfit_id in catalog.outfit_by_id:
            anchor_id = req.page_context.focused_outfit_id
    
    # Retrieve via the unified router. With anchor_id set, anchor mode kicks in
    # and blends with declared prior. Without it, regular strategy router runs.
    feed, _ = retrieval_service.get_feed(
        user_state=user_state,
        world_model=world_model,
        outfits=catalog.outfits,
        outfit_faiss_index=catalog.outfit_faiss,
        outfit_ids=catalog.outfit_ids,
        outfit_by_id=catalog.outfit_by_id,
        anchor_id=anchor_id,
        k=10,
        apply_exploration_layer=False,  # chat results stay tight to intent
    )
    
    top_outfit_card = None
    suggested_anchor_id = None
    feed_cards = []
    if feed:
        top = feed[0]
        top_outfit_card = _outfit_to_card(top, catalog)
        suggested_anchor_id = top['outfit_id']
        feed_cards = [_outfit_to_card(o, catalog) for o in feed]
    
    parsed_intent_obj = ParsedIntent(
        occasion=intent.get('occasion'),
        price_max=intent.get('price_max'),
        aesthetic=intent.get('aesthetic') or [],
        garment_focus=intent.get('garment_focus') or [],
        exclusions=intent.get('exclusions') or [],
        modesty=intent.get('modesty') or [],
    )
    
    assistant_msg = chat_service.generate_assistant_message(
        intent, feed[0] if feed else None
    )
    
    return ChatResponse(
        parsed_intent=parsed_intent_obj,
        top_outfit=top_outfit_card,
        suggested_anchor_id=suggested_anchor_id,
        feed=feed_cards,
        user_confidence_after=round(user_state.total_confidence, 3),
        assistant_message=assistant_msg,
    )
