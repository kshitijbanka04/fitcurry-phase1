"""
Pydantic models for request/response shapes.
These are the API contracts the frontend reads.
"""
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime


# ============================================================================
# Product / Outfit canonical shapes (TRD schema)
# ============================================================================

class TagFingerprint(BaseModel):
    garment: List[str] = []
    slot: Optional[str] = None
    aesthetic: List[str] = []
    occasion: List[str] = []
    color_family: List[str] = []
    fit: List[str] = []
    season: List[str] = []
    price_band: Optional[str] = None
    vocabulary: List[str] = []


class WorldModelLinks(BaseModel):
    aesthetic_clusters: List[str] = []
    trend_velocity: float = 0.0


class Popularity(BaseModel):
    saves_30d: int = 0
    purchases_30d: int = 0


class Product(BaseModel):
    product_id: str
    title: str
    brand: Optional[str] = None
    price_inr: int
    raw_attributes: Dict[str, Any] = {}
    tag_fingerprint: TagFingerprint
    tag_confidence: Dict[str, float] = {}
    world_model_links: WorldModelLinks
    popularity: Popularity
    image_url: Optional[str] = None  # populated when available


class OutfitTagFingerprint(BaseModel):
    aesthetic: List[str] = []
    occasion: List[str] = []
    color_family: List[str] = []
    season: List[str] = []
    price_band: Optional[str] = None
    total_price_inr: int = 0
    n_items: int = 0


class Outfit(BaseModel):
    outfit_id: str
    title: str
    description: str
    constituent_skus: List[str]
    tag_fingerprint: OutfitTagFingerprint
    world_model_links: WorldModelLinks
    composition_source: str  # "curator" | "algorithmic"
    approved: bool
    popularity: Popularity
    coherence_score: Optional[float] = None
    image_url: Optional[str] = None


class OutfitCard(BaseModel):
    """Outfit object shaped for feed rendering."""
    outfit_id: str
    title: str
    description: str
    aesthetic: List[str]
    occasion: List[str]
    total_price_inr: int
    n_items: int
    cluster: str  # primary cluster
    trend_velocity: float
    is_exploration: bool = False
    image_url: Optional[str] = None
    constituent_sku_previews: List[Dict[str, Any]] = []  # [{title, garment, color, price, image_url}]


# ============================================================================
# Feed endpoint
# ============================================================================

class FeedMetadata(BaseModel):
    active_strategy: str
    user_confidence: float
    exploration_share: float
    archetype_mix: Dict[str, int]


class FeedResponse(BaseModel):
    cards: List[OutfitCard]
    feed_metadata: FeedMetadata
    next_cursor: Optional[str] = None


# ============================================================================
# Chat endpoint
# ============================================================================

class PageContext(BaseModel):
    """What the user is currently looking at when they open chat.
    Lets the chat anchor responses to the user's visible context.
    """
    focused_outfit_id: Optional[str] = None  # the outfit prominently in view
    visible_outfit_ids: List[str] = []  # outfits in the current viewport
    current_view: Optional[str] = None  # 'feed' | 'outfit_detail' | 'anchor_mode'


class ChatMessage(BaseModel):
    user_id: str
    session_id: str
    message: str
    page_context: Optional[PageContext] = None


class ParsedIntent(BaseModel):
    occasion: Optional[str] = None
    price_max: Optional[int] = None
    aesthetic: List[str] = []
    garment_focus: List[str] = []
    exclusions: List[str] = []
    modesty: List[str] = []


class ChatResponse(BaseModel):
    parsed_intent: ParsedIntent
    top_outfit: Optional[OutfitCard] = None
    suggested_anchor_id: Optional[str] = None
    feed: List[OutfitCard] = []  # full feed of contextually relevant outfits
    user_confidence_after: float
    assistant_message: str


# ============================================================================
# Events endpoint
# ============================================================================

class EventRequest(BaseModel):
    user_id: str
    session_id: str
    event_type: str  # save_outfit, dismiss_outfit, save_sku, dismiss_sku, expand, share, long_dwell
    target_type: str  # outfit | sku
    target_id: str
    context: Dict[str, Any] = {}


class EventResponse(BaseModel):
    accepted: bool
    new_event_count: int
    new_total_confidence: float
    new_active_strategy: str


# ============================================================================
# Refine endpoint (the user-state breakdown surface)
# ============================================================================

class StateBreakdown(BaseModel):
    user_id: str
    total_confidence: float
    active_strategy: str
    hard_prior: Dict[str, Any]
    declared_prior: Dict[str, Any]
    emerging_prior_summary: Dict[str, Any]  # not the full centroid; summary stats
    top_clusters: List[Dict[str, Any]]
    saved_outfit_count: int
    saved_sku_count: int
    dismissed_count: int


class RefineRequest(BaseModel):
    user_id: str
    session_id: str
    adjust: Dict[str, Any]  # e.g. {"add_aesthetic": ["streetwear"], "remove_aesthetic": ["minimalist"]}


# ============================================================================
# Session bootstrap (for new users)
# ============================================================================

class SessionStartRequest(BaseModel):
    user_id: Optional[str] = None  # null for anonymous; we generate
    session_id: Optional[str] = None
    context: Dict[str, Any] = {}  # campaign_creative_tags, demographic, geo, device_class, session_time


class SessionStartResponse(BaseModel):
    user_id: str
    session_id: str
    is_new_user: bool
    cohort_match: Optional[Dict[str, Any]] = None  # n_users, mean_similarity if cohort prior was applied
    initial_strategy: str
