"""
Session bootstrapping routes.
"""
import uuid
from fastapi import APIRouter, Request, HTTPException

from app.models.schemas import SessionStartRequest, SessionStartResponse
from app.services import state as state_service

router = APIRouter()


@router.post("/session/start", response_model=SessionStartResponse)
async def start_session(req: SessionStartRequest, request: Request):
    """
    Bootstrap a session.
    - If user_id provided and exists: reuse existing user state.
    - Otherwise: create new user, derive hard_prior from context.
    - Optionally: apply cohort prior if mature users exist.
    """
    world_model = request.app.state.world_model
    
    user_id = req.user_id or f"user_{uuid.uuid4().hex[:12]}"
    session_id = req.session_id or f"sess_{uuid.uuid4().hex[:8]}"
    
    is_new = state_service.get_user(user_id) is None
    user_state = state_service.get_or_create_user(user_id)
    
    cohort_match = None
    
    if is_new and req.context:
        # Derive hard prior from context
        user_state.hard_prior = state_service.derive_hard_prior(req.context, world_model)
        
        # Try cohort warm-start (only injects tag distribution, not centroid by default)
        mature_users = state_service.list_mature_users(min_event_count=20)
        if mature_users:
            cohort_index = state_service.build_cohort_index(mature_users, world_model)
            cohort_prior = state_service.lookup_cohort_prior(user_state, cohort_index, world_model, k=20)
            if cohort_prior and cohort_prior['mean_similarity'] > 0.3:
                state_service.apply_cohort_prior(user_state, cohort_prior, weight=0.10, inject_centroid=False)
                cohort_match = {
                    "n_users": cohort_prior['n_users'],
                    "mean_similarity": round(cohort_prior['mean_similarity'], 3),
                }
    
    return SessionStartResponse(
        user_id=user_id,
        session_id=session_id,
        is_new_user=is_new,
        cohort_match=cohort_match,
        initial_strategy=user_state.active_strategy,
    )
