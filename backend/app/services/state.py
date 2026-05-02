"""
State service — UserState class, hard prior derivation, event processing.

This is the live state of the system. In V1 it's in-memory.
For Supabase deployment, swap _STATE_STORE for actual DB calls.
"""
import math
import numpy as np
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from datetime import datetime
import logging

logger = logging.getLogger(__name__)


# ============================================================================
# UserState — in-memory representation
# ============================================================================

@dataclass
class UserState:
    user_id: str
    created_at: datetime = field(default_factory=datetime.now)
    last_session_at: datetime = field(default_factory=datetime.now)
    
    hard_prior: dict = field(default_factory=lambda: {
        "confidence": 0.0,
        "tag_distribution": defaultdict(lambda: defaultdict(float)),
        "context": {},
        "exclusions": [],
    })
    declared_prior: dict = field(default_factory=lambda: {
        "confidence": 0.0,
        "tag_distribution": defaultdict(lambda: defaultdict(float)),
        "exclusions": [],
        "active_constraints": {},
    })
    emerging_prior: dict = field(default_factory=lambda: {
        "confidence": 0.0,
        "event_count": 0,
        "tag_distribution": defaultdict(lambda: defaultdict(float)),
        "rejected_tags": defaultdict(lambda: defaultdict(float)),
        "user_centroid_pos": None,
        "user_centroid_neg": None,
        "centroid_weight_pos": 0.0,
        "centroid_weight_neg": 0.0,
        "outfit_centroid": None,
        "outfit_weight": 0.0,
    })
    
    saved_skus: set = field(default_factory=set)
    saved_outfits: set = field(default_factory=set)
    dismissed_skus: set = field(default_factory=set)
    cluster_engagement: dict = field(default_factory=lambda: defaultdict(int))
    
    @property
    def total_confidence(self) -> float:
        h = self.hard_prior["confidence"]
        d = self.declared_prior["confidence"]
        e = self.emerging_prior["confidence"]
        return min(0.95, max(e, d * 0.85, h + d * 0.5 + e * 0.5))
    
    @property
    def active_strategy(self) -> str:
        has_centroid = self.emerging_prior['user_centroid_pos'] is not None
        c = self.total_confidence
        if not has_centroid:
            return "pure_context"
        if c < 0.50: return "anchor_and_expand"
        if c < 0.80: return "personalised_retrieval"
        return "personalised_retrieval"


# In-memory store (swap for Supabase calls in production)
_USER_STORE: Dict[str, UserState] = {}


def get_or_create_user(user_id: str) -> UserState:
    if user_id not in _USER_STORE:
        _USER_STORE[user_id] = UserState(user_id=user_id)
    return _USER_STORE[user_id]


def get_user(user_id: str) -> Optional[UserState]:
    return _USER_STORE.get(user_id)


def list_mature_users(min_event_count: int = 30) -> List[UserState]:
    """For cohort prior building. In production: Supabase query."""
    return [
        u for u in _USER_STORE.values() 
        if u.emerging_prior['event_count'] >= min_event_count
    ]


# ============================================================================
# Hard prior derivation
# ============================================================================

def derive_hard_prior(context: dict, world_model: dict) -> dict:
    """
    Build the Day-0 prior from referrer + landing + demographics.
    Same logic as the notebook.
    """
    prior = {
        "tag_distribution": defaultdict(lambda: defaultdict(float)),
        "context": context,
        "exclusions": [],
    }
    confidence = 0.05
    
    if context.get('campaign_creative_tags'):
        for field_name, tags in context['campaign_creative_tags'].items():
            for tag in tags:
                prior["tag_distribution"][field_name][tag] += 1.0
        confidence += 0.20
    
    user_demo = context.get('demographic', {})
    geo = context.get('geo', {})
    
    for cluster in world_model['clusters']:
        skew = cluster['demographic_skew']
        match = 1.0
        if user_demo.get('age_band'):
            match *= skew.get(f"age_{user_demo['age_band'].replace('-', '_')}", 1.0)
        if user_demo.get('gender'):
            match *= skew.get(user_demo['gender'], 1.0)
        if geo.get('tier'):
            match *= skew.get(f"city_tier_{geo['tier']}", 1.0)
        
        if match > 1.1:
            weight = (match - 1.0) * 0.3
            for field_name, tags in cluster['characteristic_tags'].items():
                for tag in tags:
                    prior["tag_distribution"][field_name][tag] += weight
    confidence += 0.10
    
    climate = geo.get('climate', '')
    if climate in ('hot-humid', 'mild', 'tropical'):
        prior["tag_distribution"]['cloth_type']['cotton'] += 0.6
        prior["tag_distribution"]['cloth_type']['linen'] += 0.4
        prior["tag_distribution"]['season']['summer'] += 1.0
    
    t = context.get('session_time', {})
    if t.get('weekday', 0) < 5 and 9 <= t.get('hour', 12) <= 18:
        prior["tag_distribution"]['occasion']['work'] += 0.5
        prior["tag_distribution"]['occasion']['casual'] += 0.3
    
    device = context.get('device_class', 'mid')
    if device == 'premium':
        prior["tag_distribution"]['price_band']['mid'] += 0.5
        prior["tag_distribution"]['price_band']['high'] += 0.4
    elif device == 'budget':
        prior["tag_distribution"]['price_band']['low'] += 0.7
    confidence += 0.05
    
    # Normalise per field
    for field_name in prior["tag_distribution"]:
        total = sum(prior["tag_distribution"][field_name].values())
        if total > 0:
            for k_ in prior["tag_distribution"][field_name]:
                prior["tag_distribution"][field_name][k_] /= total
    
    prior["confidence"] = min(confidence, 0.45)
    return prior


# ============================================================================
# Cohort priors — KNN over mature users
# ============================================================================

def hard_prior_to_vector(hard_prior: dict, world_model: dict, vocab: Optional[List] = None):
    """Flatten hard_prior tag distribution to a fixed-length vector for KNN."""
    if vocab is None:
        vocab = []
        seen = set()
        for field in ['aesthetic', 'occasion', 'cloth_type', 'color_family', 'price_band', 'season']:
            for cluster in world_model['clusters']:
                for tag in cluster['characteristic_tags'].get(field, []):
                    if (field, tag) not in seen:
                        vocab.append((field, tag))
                        seen.add((field, tag))
    
    vec = np.zeros(len(vocab), dtype='float32')
    for i, (field, tag) in enumerate(vocab):
        vec[i] = hard_prior['tag_distribution'].get(field, {}).get(tag, 0.0)
    
    return vec, vocab


def build_cohort_index(mature_users: List[UserState], world_model: dict):
    """Build a vector index over mature users for cohort lookup."""
    if not mature_users:
        return None
    
    _, vocab = hard_prior_to_vector(mature_users[0].hard_prior, world_model)
    
    vectors = []
    for u in mature_users:
        v, _ = hard_prior_to_vector(u.hard_prior, world_model, vocab)
        norm = np.linalg.norm(v)
        if norm > 0:
            v = v / norm
        vectors.append(v)
    vectors = np.vstack(vectors)
    
    return {
        "vocab": vocab,
        "vectors": vectors,
        "users": mature_users,
    }


def lookup_cohort_prior(user_state: UserState, cohort_index, world_model: dict, k: int = 20):
    """Find K nearest mature users and return their averaged emerging_prior."""
    if cohort_index is None or len(cohort_index['users']) == 0:
        return None
    
    new_vec, _ = hard_prior_to_vector(user_state.hard_prior, world_model, cohort_index['vocab'])
    norm = np.linalg.norm(new_vec)
    if norm == 0:
        return None
    new_vec = new_vec / norm
    
    sims = cohort_index['vectors'] @ new_vec
    top_k_indices = np.argsort(-sims)[:k]
    top_k_users = [cohort_index['users'][i] for i in top_k_indices]
    top_k_sims = sims[top_k_indices]
    
    cohort_tag_dist = defaultdict(lambda: defaultdict(float))
    cohort_centroid = None
    cohort_centroid_weight = 0
    
    for u, sim in zip(top_k_users, top_k_sims):
        weight = max(0, float(sim))
        for field in u.emerging_prior['tag_distribution']:
            for tag, val in u.emerging_prior['tag_distribution'][field].items():
                cohort_tag_dist[field][tag] += weight * val
        if u.emerging_prior['user_centroid_pos'] is not None:
            if cohort_centroid is None:
                cohort_centroid = u.emerging_prior['user_centroid_pos'] * weight
            else:
                cohort_centroid = cohort_centroid + u.emerging_prior['user_centroid_pos'] * weight
            cohort_centroid_weight += weight
    
    if cohort_centroid is not None and cohort_centroid_weight > 0:
        cohort_centroid /= cohort_centroid_weight
        norm = np.linalg.norm(cohort_centroid)
        if norm > 0:
            cohort_centroid /= norm
    
    for field in cohort_tag_dist:
        total = sum(cohort_tag_dist[field].values())
        if total > 0:
            for k_, v in cohort_tag_dist[field].items():
                cohort_tag_dist[field][k_] = v / total
    
    return {
        "tag_distribution": dict(cohort_tag_dist),
        "centroid": cohort_centroid,
        "n_users": len(top_k_users),
        "mean_similarity": float(top_k_sims.mean()),
    }


def apply_cohort_prior(user_state: UserState, cohort_prior, weight: float = 0.10, 
                       inject_centroid: bool = False):
    """
    Inject cohort prior into user's emerging_prior.
    
    By default we only inject tag distribution (not centroid) because the synthetic 
    mature-user centroid can pull retrieval in surprising directions.
    """
    if cohort_prior is None:
        return
    
    # Only inject tag distribution at low weight
    for field, dist in cohort_prior['tag_distribution'].items():
        for tag, val in dist.items():
            user_state.emerging_prior['tag_distribution'][field][tag] += weight * val
    
    # Centroid injection only when explicitly requested AND match is high
    if inject_centroid and cohort_prior['centroid'] is not None and cohort_prior['mean_similarity'] > 0.7:
        user_state.emerging_prior['user_centroid_pos'] = cohort_prior['centroid'].copy()
        user_state.emerging_prior['centroid_weight_pos'] = weight


# ============================================================================
# Event processing
# ============================================================================

PRECISION_WEIGHTS = {
    'save_outfit': 1.2,
    'save_sku': 1.0,
    'add_to_cart': 1.2,
    'purchase': 1.5,
    'share': 0.9,
    'expand': 0.4,
    'long_dwell': 0.2,
    'dismiss_outfit': -1.2,
    'dismiss_sku': -1.0,
    'quick_back': -0.2,
}


def emit_outfit_event(user_state: UserState, event_type: str, outfit_id: str,
                      outfit_by_id: dict, sku_to_idx: dict, prod_emb_joint, product_by_sku: dict):
    """Process an outfit-level event. Updates centroids + tag distribution + counts."""
    if event_type not in PRECISION_WEIGHTS:
        raise ValueError(f"unknown event type {event_type}")
    
    if outfit_id not in outfit_by_id:
        raise ValueError(f"outfit not found: {outfit_id}")
    
    w = PRECISION_WEIGHTS[event_type]
    outfit = outfit_by_id[outfit_id]
    
    if 'save' in event_type:
        user_state.saved_outfits.add(outfit_id)
        for sku in outfit['constituent_skus']:
            user_state.saved_skus.add(sku)
        for cluster in outfit['world_model_links']['aesthetic_clusters']:
            user_state.cluster_engagement[cluster] += 1
    elif 'dismiss' in event_type:
        for sku in outfit['constituent_skus']:
            user_state.dismissed_skus.add(sku)
    
    outfit_emb = np.array(outfit['embedding_joint'])
    
    # Outfit centroid update
    if w > 0:
        old = user_state.emerging_prior.get('outfit_centroid')
        old_w = user_state.emerging_prior.get('outfit_weight', 0)
        if old is None:
            new = outfit_emb.copy()
            new_w = w
        else:
            new = (old * old_w + outfit_emb * w) / (old_w + w)
            new = new / np.linalg.norm(new)
            new_w = old_w + w
        user_state.emerging_prior['outfit_centroid'] = new
        user_state.emerging_prior['outfit_weight'] = new_w
    
    # SKU-level centroid update (proportional)
    abs_w = abs(w) / max(1, len(outfit['constituent_skus']))
    sign = 1 if w > 0 else -1
    
    for sku in outfit['constituent_skus']:
        if sku not in sku_to_idx:
            continue
        idx = sku_to_idx[sku]
        emb = prod_emb_joint[idx]
        
        if sign > 0:
            old = user_state.emerging_prior['user_centroid_pos']
            old_w = user_state.emerging_prior['centroid_weight_pos']
            if old is None:
                new = emb.copy()
                new_w = abs_w
            else:
                new = (old * old_w + emb * abs_w) / (old_w + abs_w)
                new = new / np.linalg.norm(new)
                new_w = old_w + abs_w
            user_state.emerging_prior['user_centroid_pos'] = new
            user_state.emerging_prior['centroid_weight_pos'] = new_w
        else:
            old = user_state.emerging_prior['user_centroid_neg']
            old_w = user_state.emerging_prior['centroid_weight_neg']
            if old is None:
                new = emb.copy()
                new_w = abs_w
            else:
                new = (old * old_w + emb * abs_w) / (old_w + abs_w)
                new = new / np.linalg.norm(new)
                new_w = old_w + abs_w
            user_state.emerging_prior['user_centroid_neg'] = new
            user_state.emerging_prior['centroid_weight_neg'] = new_w
    
    # Tag distribution
    target = (user_state.emerging_prior['tag_distribution'] if w > 0
              else user_state.emerging_prior['rejected_tags'])
    abs_w_full = abs(w)
    for field in ['aesthetic', 'occasion', 'color_family', 'season']:
        vals = outfit['tag_fingerprint'].get(field) or []
        if not isinstance(vals, list):
            vals = [vals]
        for v in vals:
            target[field][v] += abs_w_full
    
    per_sku_w = abs_w_full * 0.5 / max(1, len(outfit['constituent_skus']))
    for sku in outfit['constituent_skus']:
        if sku not in product_by_sku:
            continue
        p = product_by_sku[sku]
        for field in ['aesthetic', 'occasion', 'cloth_type', 'color_family', 'garment', 'fit']:
            vals = p['tag_fingerprint'].get(field) or []
            if not isinstance(vals, list):
                vals = [vals]
            for v in vals:
                target[field][v] += per_sku_w
    
    user_state.emerging_prior['event_count'] += 1
    n = user_state.emerging_prior['event_count']
    user_state.emerging_prior['confidence'] = min(0.85, math.log(1 + n) / math.log(50))
    user_state.last_session_at = datetime.now()


def apply_chat_intent(user_state: UserState, intent: dict):
    """Update declared_prior from a parsed chat intent."""
    if intent.get('occasion'):
        user_state.declared_prior['tag_distribution']['occasion'][intent['occasion']] += 1.0
    for vibe in intent.get('aesthetic') or []:
        user_state.declared_prior['tag_distribution']['aesthetic'][vibe] += 1.0
    for g in intent.get('garment_focus') or []:
        user_state.declared_prior['tag_distribution']['garment'][g] += 1.0
    if intent.get('price_max'):
        user_state.declared_prior['active_constraints']['price_band_max'] = intent['price_max']
    user_state.declared_prior['exclusions'].extend(intent.get('exclusions') or [])
    user_state.declared_prior['confidence'] = min(
        0.85,
        user_state.declared_prior['confidence'] + 0.4
    )
