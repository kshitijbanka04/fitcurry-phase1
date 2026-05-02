// Typed wrappers around the backend REST API

import type {
  ChatResponse, FeedResponse, OutfitCard, OutfitDetail, PageContext,
  RefineResponse, SessionStartResponse,
} from "./types";

const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE || "http://localhost:8765";

async function jsonFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    cache: "no-store",
    ...init,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText}: ${text.slice(0, 200)}`);
  }
  return res.json() as Promise<T>;
}

// ---- Backend ⇄ Frontend shape adapters ------------------------------------
// Backend Pydantic models name some fields differently than the FE types
// (cluster/archetype, constituent_sku_previews/preview_skus). Normalise here so
// components see a consistent shape.

function normalizeOutfitCard(raw: any): OutfitCard {
  const previews = raw.preview_skus || raw.constituent_sku_previews || [];
  return {
    ...raw,
    archetype: raw.archetype || raw.cluster,
    preview_skus: previews.map((p: any) => ({
      product_id: p.product_id,
      title: p.title,
      slot: p.slot,
      price_inr: p.price_inr ?? 0,
      image_url: p.image_url ?? null,
      color_hex: p.color_hex || (Array.isArray(p.color) ? p.color[0] : p.color),
    })),
  };
}

function normalizeFeedResponse(raw: any): FeedResponse {
  return {
    ...raw,
    cards: (raw.cards || []).map(normalizeOutfitCard),
  };
}

function normalizeOutfitDetail(raw: any): OutfitDetail {
  const fullSkus = raw.constituent_skus || [];
  const constituentIds = fullSkus.map((s: any) =>
    typeof s === "string" ? s : s.product_id
  );
  const previewSkus = fullSkus
    .filter((s: any) => typeof s !== "string")
    .map((s: any) => ({
      product_id: s.product_id,
      title: s.title,
      slot: s.tag_fingerprint?.slot,
      price_inr: s.price_inr ?? 0,
      image_url: s.image_url ?? null,
      color_hex: s.tag_fingerprint?.color_family?.[0],
    }));
  return {
    ...raw,
    archetype: raw.archetype || raw.cluster,
    n_items: raw.n_items ?? fullSkus.length,
    constituent_skus: constituentIds,
    full_skus: fullSkus.filter((s: any) => typeof s !== "string"),
    preview_skus: previewSkus,
  };
}

function normalizeChatResponse(raw: any): ChatResponse {
  return {
    ...raw,
    top_outfit: raw.top_outfit ? normalizeOutfitCard(raw.top_outfit) : null,
    feed: (raw.feed || []).map(normalizeOutfitCard),
  };
}

export interface SessionStartContext {
  demographic?: { age_band?: string; gender?: string };
  geo?: { city?: string; tier?: number; climate?: string };
  device_class?: string;
  campaign_creative_tags?: Record<string, string[]>;
  session_time?: { hour?: number; weekday?: number };
}

export const api = {
  startSession: (ctx: SessionStartContext) =>
    jsonFetch<SessionStartResponse>("/session/start", {
      method: "POST",
      body: JSON.stringify(ctx),
    }),

  getFeed: (params: {
    user_id: string;
    session_id: string;
    k?: number;
    anchor_id?: string;
  }) => {
    const sp = new URLSearchParams();
    sp.set("user_id", params.user_id);
    sp.set("session_id", params.session_id);
    if (params.k) sp.set("k", String(params.k));
    if (params.anchor_id) sp.set("anchor_id", params.anchor_id);
    return jsonFetch<any>(`/feed?${sp.toString()}`).then(normalizeFeedResponse);
  },

  getOutfit: (id: string) =>
    jsonFetch<any>(`/outfits/${id}`).then(normalizeOutfitDetail),

  chat: (params: {
    user_id: string;
    session_id: string;
    message: string;
    page_context?: PageContext;
  }) =>
    jsonFetch<any>("/chat", {
      method: "POST",
      body: JSON.stringify(params),
    }).then(normalizeChatResponse),

  emitEvent: (params: {
    user_id: string;
    session_id: string;
    event_type: string;
    target_type: "outfit" | "sku";
    target_id: string;
    context?: Record<string, any>;
  }) =>
    jsonFetch<any>("/events", {
      method: "POST",
      body: JSON.stringify({ context: {}, ...params }),
    }),

  refine: (user_id: string) =>
    jsonFetch<RefineResponse>(`/refine/${user_id}`),

  getSaved: (user_id: string) =>
    jsonFetch<{
      user_id: string;
      saved_outfits: any[];
      saved_skus: any[];
    }>(`/saved/${user_id}`).then(r => ({
      ...r,
      saved_outfits: r.saved_outfits.map(normalizeOutfitCard),
    })),
};
