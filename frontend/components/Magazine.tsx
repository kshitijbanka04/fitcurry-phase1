"use client";

import { useEffect, useState, useCallback } from "react";
import { useSession } from "@/components/SessionProvider";
import { api } from "@/lib/api";
import type { FeedResponse, OutfitCard as OutfitCardType } from "@/lib/types";
import OutfitCard from "@/components/OutfitCard";
import StylistChat from "@/components/StylistChat";
import DebugBadge from "@/components/DebugBadge";

interface Props {
  anchorId?: string;
}

export default function Magazine({ anchorId }: Props) {
  const { userId, sessionId, isReady } = useSession();
  const [feed, setFeed] = useState<FeedResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [focusedOutfitId, setFocusedOutfitId] = useState<string | undefined>(undefined);

  const fetchFeed = useCallback(async () => {
    if (!userId || !sessionId) return;
    setLoading(true);
    try {
      const resp = await api.getFeed({
        user_id: userId,
        session_id: sessionId,
        k: 12,
        anchor_id: anchorId,
      });
      setFeed(resp);
    } catch (e) {
      console.error("Feed fetch failed:", e);
    } finally {
      setLoading(false);
    }
  }, [userId, sessionId, anchorId]);

  useEffect(() => {
    if (isReady) fetchFeed();
  }, [isReady, fetchFeed]);

  // Update focused outfit as user scrolls (intersection observer)
  useEffect(() => {
    if (!feed?.cards.length) return;
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter(e => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio);
        if (visible[0]) {
          setFocusedOutfitId(visible[0].target.getAttribute("data-outfit-id") || undefined);
        }
      },
      { threshold: [0.3, 0.5, 0.8] }
    );
    document.querySelectorAll("[data-outfit-id]").forEach(el => observer.observe(el));
    return () => observer.disconnect();
  }, [feed]);

  const handleSave = async (outfit: OutfitCardType) => {
    try {
      await api.emitEvent({
        user_id: userId,
        session_id: sessionId,
        event_type: "save_outfit",
        target_type: "outfit",
        target_id: outfit.outfit_id,
      });
      // Refresh feed to reflect new state
      fetchFeed();
    } catch (e) { console.error(e); }
  };

  const handleDismiss = async (outfit: OutfitCardType) => {
    try {
      await api.emitEvent({
        user_id: userId,
        session_id: sessionId,
        event_type: "dismiss_outfit",
        target_type: "outfit",
        target_id: outfit.outfit_id,
      });
      fetchFeed();
    } catch (e) { console.error(e); }
  };

  if (!isReady || loading || !feed) {
    return <LoadingState />;
  }

  const cards = feed.cards;
  const visibleIds = cards.map(c => c.outfit_id);

  return (
    <div className="min-h-screen pb-32">
      <Masthead anchorId={anchorId} />

      <main className="max-w-7xl mx-auto px-6 md:px-12">
        {anchorId && (
          <div className="my-8 pb-6 border-b border-ink/10">
            <p className="text-xs font-mono uppercase tracking-[0.2em] text-muted mb-1">
              Anchored mode
            </p>
            <p className="font-display text-2xl text-ink">
              More like the outfit you tapped.
            </p>
          </div>
        )}

        {/* Editorial section heading */}
        {!anchorId && (
          <section className="pt-12 pb-8 border-b border-ink/10">
            <p className="text-xs font-mono uppercase tracking-[0.2em] text-muted mb-2">
              Issue · {new Date().toLocaleString("en-GB", { month: "long", year: "numeric" })}
            </p>
            <h1 className="font-display text-5xl md:text-7xl leading-[0.95] tracking-tightest text-ink text-balance">
              On the Scroll <span className="italic font-light text-terracotta">Today</span>
            </h1>
            <p className="mt-4 max-w-xl text-muted text-sm leading-relaxed">
              An issue that adapts to you. The first scroll is shaped by who you might be;
              every save and skip refines what comes next.
            </p>
          </section>
        )}

        {/* Magazine grid */}
        <section className="grid grid-cols-12 gap-x-6 gap-y-12 mt-12">
          {cards.map((card, i) => {
            const variant = i === 0 ? "hero" : i % 5 === 0 ? "standard" : "compact";
            const colSpan = {
              hero: "col-span-12 md:col-span-7 row-span-2",
              standard: "col-span-12 md:col-span-5",
              compact: "col-span-12 md:col-span-4",
            }[variant];
            return (
              <div
                key={card.outfit_id}
                data-outfit-id={card.outfit_id}
                className={colSpan}
              >
                <OutfitCard
                  outfit={card}
                  variant={variant}
                  index={i}
                  onSave={handleSave}
                  onDismiss={handleDismiss}
                />
              </div>
            );
          })}
        </section>
      </main>

      {/* Persistent stylist chat */}
      <StylistChat
        pageContext={{
          focused_outfit_id: focusedOutfitId,
          visible_outfit_ids: visibleIds,
          current_view: anchorId ? "anchor_mode" : "feed",
        }}
      />

      {/* Debug strategy badge */}
      <DebugBadge metadata={feed.feed_metadata} />
    </div>
  );
}

function Masthead({ anchorId }: { anchorId?: string }) {
  return (
    <header className="border-b border-ink/10 bg-cream/80 backdrop-blur-sm sticky top-0 z-30">
      <div className="max-w-7xl mx-auto px-6 md:px-12 py-3 flex items-baseline justify-between">
        <a href="/" className="flex items-baseline gap-3">
          <span className="font-display text-xl tracking-tightest text-ink">fitcurry</span>
          <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-muted hidden md:inline">
            fashion intelligence
          </span>
        </a>
        <nav className="flex items-center gap-5 text-[11px] font-mono uppercase tracking-wider text-muted">
          {anchorId && <a href="/" className="hover:text-ink">↑ All issues</a>}
          <a href="/saved" className="hover:text-ink">Saved</a>
        </nav>
      </div>
    </header>
  );
}

function LoadingState() {
  return (
    <div className="min-h-screen flex items-center justify-center">
      <div className="text-center">
        <div className="font-display text-3xl text-ink">fitcurry</div>
        <div className="mt-3 text-xs font-mono uppercase tracking-[0.2em] text-muted">
          tuning the issue<span className="animate-pulse">...</span>
        </div>
      </div>
    </div>
  );
}
