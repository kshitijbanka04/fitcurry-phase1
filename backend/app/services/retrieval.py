"""
Retrieval service — strategy router + retrieval implementations.
Ports the notebook logic. Single source of truth for feed generation.

Key fixes vs initial notebook:
- Declared prior shifts the *query vector*, not just the score (so chat genuinely pivots feed)
- Cohort priors only inject into tag distribution by default; centroid only when match is high
"""
import math
import random
import numpy as np
import faiss
from collections import defaultdict, Counter
from typing import Optional, List, Dict, Any, Tuple
import logging

logger = logging.getLogger(__name__)


# ============================================================================
# Helpers
# ============================================================================

def _get_blended_query(user_state, world_model, prefer_outfit_centroid: bool = True):
    """
    Build the ANN query vector by blending:
    - Base centroid (outfit_centroid if exists, else user_centroid_pos)
    - Cluster centroids weighted by declared prior strength
    
    This is the key fix: when a user types "wedding guest" in chat, the query 
    shifts toward wedding-guest cluster centroids, even if their saved-items 
    centroid is in minimalist territory.
    
    Blend strength scales with how *specific* the declared signal is:
    - Just an aesthetic mentioned: ~30% declared influence
    - An aesthetic + occasion: ~60% declared influence
    - An aesthetic + occasion + garment: ~80% declared influence
    
    The intuition: a user saying "wedding guest under 4k" has stated very specific 
    intent that should dominate over their general taste from saved items.
    """
    base_centroid = None
    if prefer_outfit_centroid:
        base_centroid = user_state.emerging_prior.get('outfit_centroid')
    if base_centroid is None:
        base_centroid = user_state.emerging_prior.get('user_centroid_pos')
    
    declared_aesthetic = user_state.declared_prior['tag_distribution'].get('aesthetic', {})
    declared_occasion = user_state.declared_prior['tag_distribution'].get('occasion', {})
    declared_garment = user_state.declared_prior['tag_distribution'].get('garment', {})
    
    # Count how many distinct declared signals there are
    n_signals = sum([
        bool(declared_aesthetic),
        bool(declared_occasion),
        bool(declared_garment),
    ])
    
    has_strong_declared = n_signals > 0
    
    if not has_strong_declared or base_centroid is None:
        return base_centroid
    
    # Find clusters whose characteristic_tags overlap with declared prior
    matching_clusters = []
    for cluster in world_model['clusters']:
        match_score = 0.0
        for tag in cluster['characteristic_tags'].get('vibe', []):
            match_score += declared_aesthetic.get(tag, 0)
        for tag in cluster['characteristic_tags'].get('occasion', []):
            match_score += declared_occasion.get(tag, 0)
        if match_score > 0.5:
            matching_clusters.append((cluster, match_score))
    
    if not matching_clusters:
        return base_centroid
    
    # Average top-3 matching cluster centroids weighted by match strength
    matching_clusters.sort(key=lambda x: -x[1])
    top_clusters = matching_clusters[:3]
    declared_centroid = np.zeros_like(base_centroid)
    total_weight = 0.0
    for cluster, w in top_clusters:
        cluster_centroid = np.array(cluster['centroid'], dtype='float32')
        declared_centroid = declared_centroid + cluster_centroid * w
        total_weight += w
    declared_centroid /= total_weight
    norm = np.linalg.norm(declared_centroid)
    if norm > 0:
        declared_centroid = declared_centroid / norm
    
    # Blend strength scales with signal specificity
    # When occasion is declared, the user is making a specific in-the-moment ask
    # that should heavily override their baseline taste from saved items.
    decl_conf = user_state.declared_prior.get('confidence', 0)
    has_occasion = bool(declared_occasion)
    
    if has_occasion:
        # Strong intent — let chat dominate. The user is asking for something
        # different from their baseline browse.
        if n_signals >= 3:
            blend_alpha = 0.95
        elif n_signals == 2:
            blend_alpha = 0.85
        else:
            blend_alpha = 0.75
    else:
        # Aesthetic-only declaration — softer shift
        if n_signals >= 2:
            blend_alpha = 0.55
        else:
            blend_alpha = 0.35
    
    # Decay by declared confidence (newer declarations weigh more)
    blend_alpha = blend_alpha * min(1.0, decl_conf / 0.4)
    
    blended = blend_alpha * declared_centroid + (1 - blend_alpha) * base_centroid
    norm = np.linalg.norm(blended)
    if norm > 0:
        blended = blended / norm
    
    return blended


def _excluded_outfits(user_state, outfits) -> set:
    """Outfits to exclude from feed (already saved or contains dismissed SKU)."""
    excl = set(user_state.saved_outfits)
    for o in outfits:
        if any(s in user_state.dismissed_skus for s in o['constituent_skus']):
            excl.add(o['outfit_id'])
    return excl


# ============================================================================
# Stage 1: pure_context (no centroid yet)
# ============================================================================

def retrieve_pure_context(user_state, world_model, outfits, k: int = 10):
    """
    Day-0 retrieval: cluster-mediated sampling using hard prior + demographic skew.
    No user centroid available, so we sample diversity from top-matched clusters.
    """
    prior_dist = user_state.hard_prior['tag_distribution']
    user_demo = user_state.hard_prior['context'].get('demographic', {})
    geo = user_state.hard_prior['context'].get('geo', {})
    excluded = _excluded_outfits(user_state, outfits)
    
    # Score each cluster
    cluster_scores = []
    for cluster in world_model['clusters']:
        tag_score = 0.0
        for field, dist in prior_dist.items():
            for tag in cluster['characteristic_tags'].get(field, []):
                tag_score += dist.get(tag, 0)
        
        skew = cluster['demographic_skew']
        demo_mult = 1.0
        if user_demo.get('age_band'):
            demo_mult *= skew.get(f"age_{user_demo['age_band'].replace('-', '_')}", 1.0)
        if user_demo.get('gender'):
            demo_mult *= skew.get(user_demo['gender'], 1.0)
        if geo.get('tier'):
            demo_mult *= skew.get(f"city_tier_{geo['tier']}", 1.0)
        
        trend_bonus = 1 + 0.2 * cluster.get('trend_velocity', 0)
        cluster_scores.append((cluster, tag_score * demo_mult * trend_bonus))
    
    cluster_scores.sort(key=lambda x: -x[1])
    chosen_clusters = cluster_scores[:5]
    
    # Sample from each, dedupe
    feed_ids = set()
    feed = []
    per_cluster_quota = max(1, k // len(chosen_clusters))
    
    for cluster, _ in chosen_clusters:
        cluster_id = cluster['cluster_id']
        cluster_outfits = [
            o for o in outfits
            if cluster_id in o['world_model_links']['aesthetic_clusters']
            and o['outfit_id'] not in excluded
            and o['outfit_id'] not in feed_ids
            and o.get('approved', True)
        ]
        cluster_outfits.sort(key=lambda o: -o['popularity']['saves_30d'])
        added = 0
        for o in cluster_outfits:
            feed.append(o)
            feed_ids.add(o['outfit_id'])
            added += 1
            if added >= per_cluster_quota:
                break
        if len(feed) >= k:
            break
    
    return feed[:k]


# ============================================================================
# Stage 2 & 3: centroid-based retrieval (with declared-prior query shift)
# ============================================================================

def retrieve_centroid(user_state, world_model, outfits, outfit_faiss_index, 
                      outfit_ids, outfit_by_id, k: int = 10, beta: float = 0.3):
    """
    Stages 2 + 3 retrieval. ANN over a blended query that combines:
    - User's centroid (saved-item style)
    - Cluster centroids matching declared prior (chat-driven intent)
    
    beta = strength of negative centroid penalty.
    """
    query = _get_blended_query(user_state, world_model, prefer_outfit_centroid=True)
    
    if query is None:
        return retrieve_pure_context(user_state, world_model, outfits, k)
    
    centroid_neg = user_state.emerging_prior.get('user_centroid_neg')
    excluded = _excluded_outfits(user_state, outfits)
    composite_excl = list(set(
        user_state.declared_prior.get('exclusions', []) + 
        user_state.hard_prior.get('exclusions', [])
    ))
    max_price = user_state.declared_prior.get('active_constraints', {}).get('price_band_max')
    
    # ANN over outfit embeddings
    D, I = outfit_faiss_index.search(query.reshape(1, -1).astype('float32'), 200)
    
    candidates = []
    for d, idx in zip(D[0], I[0]):
        oid = outfit_ids[idx]
        if oid in excluded:
            continue
        o = outfit_by_id[oid]
        if not o.get('approved', True):
            continue
        # Exclusions
        if any(excl in (o['tag_fingerprint'].get('color_family') or []) for excl in composite_excl):
            continue
        if max_price and o['tag_fingerprint'].get('total_price_inr', 0) > max_price:
            continue
        
        score = float(d)
        if centroid_neg is not None:
            outfit_emb = np.array(o['embedding_joint'])
            neg_sim = float(np.dot(outfit_emb, centroid_neg))
            score -= beta * neg_sim
        
        # Tag overlap bonus
        tag_bonus = 0
        for field_name in ['aesthetic', 'occasion', 'color_family']:
            user_dist_decl = user_state.declared_prior['tag_distribution'].get(field_name, {})
            user_dist_emer = user_state.emerging_prior['tag_distribution'].get(field_name, {})
            vals = o['tag_fingerprint'].get(field_name) or []
            for v in vals:
                tag_bonus += user_dist_decl.get(v, 0) + 0.7 * user_dist_emer.get(v, 0)
        score += 0.20 * tag_bonus
        
        # Hard occasion-match boost — declared occasion should heavily favor matching outfits
        # This is correct product behavior: when user types "wedding guest", outfits actually
        # tagged wedding-guest should surface, not just outfits near the user's saved-items centroid.
        declared_occasions = user_state.declared_prior['tag_distribution'].get('occasion', {})
        if declared_occasions:
            outfit_occasions = set(o['tag_fingerprint'].get('occasion') or [])
            occasion_match_score = sum(
                weight for occ, weight in declared_occasions.items() 
                if occ in outfit_occasions
            )
            if occasion_match_score > 0:
                score += 0.5 * occasion_match_score  # heavy boost for occasion match
        
        candidates.append((o, score))
    
    candidates.sort(key=lambda x: -x[1])
    
    # Cluster-diversity constraint
    cluster_counts = defaultdict(int)
    selected = []
    for o, _ in candidates:
        clusters = o['world_model_links']['aesthetic_clusters']
        if any(cluster_counts[c] >= 3 for c in clusters):
            continue
        selected.append(o)
        for c in clusters:
            cluster_counts[c] += 1
        if len(selected) >= k:
            break
    
    return selected


# ============================================================================
# Anchor mode
# ============================================================================

def retrieve_anchored(user_state, anchor_outfit_id: str, outfits, outfit_faiss_index,
                      outfit_ids, outfit_by_id, k: int = 10):
    """
    Show outfits similar to a specific anchor.
    Tight ANN around anchor's embedding with light user-state bias.
    """
    if anchor_outfit_id not in outfit_by_id:
        return []
    
    anchor = outfit_by_id[anchor_outfit_id]
    anchor_emb = np.array(anchor['embedding_joint'])
    
    user_centroid = user_state.emerging_prior.get('outfit_centroid')
    if user_centroid is None:
        user_centroid = user_state.emerging_prior.get('user_centroid_pos')
    
    if user_centroid is not None:
        query = 0.8 * anchor_emb + 0.2 * user_centroid
        norm = np.linalg.norm(query)
        if norm > 0:
            query = query / norm
    else:
        query = anchor_emb
    
    D, I = outfit_faiss_index.search(query.reshape(1, -1).astype('float32'), 50)
    
    excluded = user_state.saved_outfits | {anchor_outfit_id}
    composite_excl = list(set(
        user_state.declared_prior.get('exclusions', []) + 
        user_state.hard_prior.get('exclusions', [])
    ))
    
    candidates = []
    for d, idx in zip(D[0], I[0]):
        oid = outfit_ids[idx]
        if oid in excluded:
            continue
        o = outfit_by_id[oid]
        if not o.get('approved', True):
            continue
        if any(excl in (o['tag_fingerprint'].get('color_family') or []) for excl in composite_excl):
            continue
        candidates.append((o, float(d)))
    
    candidates.sort(key=lambda x: -x[1])
    return [o for o, _ in candidates[:k]]


# ============================================================================
# Exploration mechanisms
# ============================================================================

def exploration_epsilon_greedy(user_state, world_model, outfits, n: int = 2, exclude_ids: Optional[set] = None):
    """Pick outfits from random clusters weighted by demographic skew."""
    exclude_ids = exclude_ids or set()
    excluded = user_state.saved_outfits | exclude_ids
    
    user_demo = user_state.hard_prior['context'].get('demographic', {})
    geo = user_state.hard_prior['context'].get('geo', {})
    
    cluster_weights = []
    for cluster in world_model['clusters']:
        skew = cluster['demographic_skew']
        match = 1.0
        if user_demo.get('age_band'):
            match *= skew.get(f"age_{user_demo['age_band'].replace('-', '_')}", 1.0)
        if user_demo.get('gender'):
            match *= skew.get(user_demo['gender'], 1.0)
        if geo.get('tier'):
            match *= skew.get(f"city_tier_{geo['tier']}", 1.0)
        cluster_weights.append(max(0.1, match))
    
    weights = np.array(cluster_weights) / np.sum(cluster_weights)
    sampled_indices = np.random.choice(
        len(world_model['clusters']),
        size=min(n, len(world_model['clusters'])),
        replace=False, p=weights
    )
    
    explored = []
    for idx in sampled_indices:
        cluster_id = world_model['clusters'][idx]['cluster_id']
        candidates = [
            o for o in outfits
            if cluster_id in o['world_model_links']['aesthetic_clusters']
            and o['outfit_id'] not in excluded
            and o.get('approved', True)
        ]
        if candidates:
            candidates.sort(key=lambda o: -o['popularity']['saves_30d'])
            explored.append(candidates[0])
    
    return explored


def exploration_trend_injection(user_state, world_model, outfits, n: int = 1, exclude_ids: Optional[set] = None):
    """Surface high-trend-velocity outfits user hasn't seen."""
    exclude_ids = exclude_ids or set()
    excluded = user_state.saved_outfits | exclude_ids
    
    trending_clusters = sorted(
        world_model['clusters'],
        key=lambda c: -c.get('trend_velocity', 0)
    )[:3]
    
    explored = []
    for cluster in trending_clusters:
        cluster_id = cluster['cluster_id']
        candidates = [
            o for o in outfits
            if cluster_id in o['world_model_links']['aesthetic_clusters']
            and o['outfit_id'] not in excluded
            and o.get('approved', True)
        ]
        if candidates:
            candidates.sort(key=lambda o: -o['popularity']['saves_30d'])
            explored.append(candidates[0])
            if len(explored) >= n:
                break
    
    return explored


def exploration_negative_space(user_state, world_model, outfits, n: int = 1, exclude_ids: Optional[set] = None):
    """Surface outfits from clusters user has never engaged with positively."""
    exclude_ids = exclude_ids or set()
    excluded = user_state.saved_outfits | exclude_ids
    
    all_clusters = set(c['cluster_id'] for c in world_model['clusters'])
    engaged = set(user_state.cluster_engagement.keys())
    unengaged = list(all_clusters - engaged)
    
    if not unengaged:
        return []
    
    random.shuffle(unengaged)
    for cluster_id in unengaged[:3]:
        candidates = [
            o for o in outfits
            if cluster_id in o['world_model_links']['aesthetic_clusters']
            and o['outfit_id'] not in excluded
            and o.get('approved', True)
        ]
        if candidates:
            candidates.sort(key=lambda o: -o['popularity']['saves_30d'])
            return [candidates[0]][:n]
    
    return []


def apply_exploration(main_feed, user_state, world_model, outfits, total_k: int = 10):
    """Combine main feed with three exploration mechanisms."""
    main_ids = set(o['outfit_id'] for o in main_feed)
    n_main = max(6, total_k - 4)
    main_kept = main_feed[:n_main]
    main_ids = set(o['outfit_id'] for o in main_kept)
    
    epsilon_picks = []
    if random.random() < 0.5:
        epsilon_picks = exploration_epsilon_greedy(
            user_state, world_model, outfits, n=2, exclude_ids=main_ids
        )
    
    used = main_ids | {o['outfit_id'] for o in epsilon_picks}
    trending = exploration_trend_injection(
        user_state, world_model, outfits, n=1, exclude_ids=used
    )
    
    used = used | {o['outfit_id'] for o in trending}
    neg_space = []
    if random.random() < 0.3:
        neg_space = exploration_negative_space(
            user_state, world_model, outfits, n=1, exclude_ids=used
        )
    
    final = list(main_kept)
    extras = epsilon_picks + trending + neg_space
    insert_positions = [3, 6, 8]
    for i, extra in enumerate(extras):
        if i < len(insert_positions):
            pos = insert_positions[i]
            if pos < len(final):
                final.insert(pos, extra)
            else:
                final.append(extra)
    
    # Mark which are exploration cards (for frontend transparency)
    exploration_ids = {o['outfit_id'] for o in extras}
    for o in final:
        o['_is_exploration'] = o['outfit_id'] in exploration_ids
    
    return final[:total_k]


# ============================================================================
# Main router
# ============================================================================

def get_feed(user_state, world_model, outfits, outfit_faiss_index, outfit_ids, outfit_by_id,
             anchor_id: Optional[str] = None, k: int = 10, apply_exploration_layer: bool = True):
    """
    Single entry point for /feed.
    Routes based on:
    - anchor_id present? -> anchor mode
    - else: strategy router based on user_state.active_strategy
    """
    if anchor_id is not None:
        feed = retrieve_anchored(user_state, anchor_id, outfits, outfit_faiss_index, outfit_ids, outfit_by_id, k=k)
        for o in feed:
            o['_is_exploration'] = False
        return feed, "anchor_mode"
    
    strategy = user_state.active_strategy
    
    if strategy == "pure_context":
        main = retrieve_pure_context(user_state, world_model, outfits, k=k)
    else:
        beta = 0.3 if strategy == "anchor_and_expand" else 0.4
        main = retrieve_centroid(
            user_state, world_model, outfits, outfit_faiss_index,
            outfit_ids, outfit_by_id, k=k, beta=beta
        )
    
    if apply_exploration_layer:
        feed = apply_exploration(main, user_state, world_model, outfits, total_k=k)
    else:
        feed = main[:k]
        for o in feed:
            o['_is_exploration'] = False
    
    return feed, strategy
