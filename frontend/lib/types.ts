// API contract types — kept in sync with backend/app/models/schemas.py

export interface Product {
  product_id: string;
  title: string;
  brand?: string;
  price_inr: number;
  image_url?: string | null;
  raw_attributes: Record<string, any>;
  tag_fingerprint: {
    garment: string[];
    slot?: string;
    aesthetic: string[];
    occasion: string[];
    color_family: string[];
    fit: string[];
    season: string[];
    price_band?: string;
  };
  world_model_links: {
    aesthetic_clusters: string[];
    trend_velocity: number;
  };
  popularity: { saves_30d: number; purchases_30d: number };
}

export interface OutfitCard {
  outfit_id: string;
  title: string;
  description?: string;
  total_price_inr: number;
  n_items: number;
  archetype?: string;
  hero_color?: string; // for placeholder
  trend_velocity?: number;
  preview_skus: Array<{
    product_id: string;
    title: string;
    slot?: string;
    price_inr: number;
    image_url?: string | null;
    color_hex?: string;
  }>;
}

export interface FeedMetadata {
  active_strategy: string;
  user_confidence: number;
  exploration_share: number;
  archetype_mix: Record<string, number>;
}

export interface FeedResponse {
  cards: OutfitCard[];
  feed_metadata: FeedMetadata;
  next_cursor?: string | null;
}

export interface ParsedIntent {
  occasion?: string | null;
  price_max?: number | null;
  aesthetic: string[];
  garment_focus: string[];
  exclusions: string[];
  modesty: string[];
}

export interface PageContext {
  focused_outfit_id?: string | null;
  visible_outfit_ids?: string[];
  current_view?: string | null;
}

export interface ChatResponse {
  parsed_intent: ParsedIntent;
  top_outfit?: OutfitCard | null;
  suggested_anchor_id?: string | null;
  feed: OutfitCard[];
  user_confidence_after: number;
  assistant_message: string;
}

export interface SessionStartResponse {
  user_id: string;
  session_id: string;
  is_new_user: boolean;
  cohort_match?: { mean_similarity: number; n_users: number } | null;
  initial_strategy: string;
}

export interface RefineResponse {
  user_id: string;
  total_confidence: number;
  active_strategy: string;
  hard_prior: any;
  declared_prior: any;
  emerging_prior_summary: any;
  top_clusters: Array<[string, number]>;
  saved_outfits_count: number;
  saved_skus_count: number;
}

export interface OutfitDetail extends OutfitCard {
  constituent_skus: string[];
  full_skus: Product[];
  tag_fingerprint: any;
}
