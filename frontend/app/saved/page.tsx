"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/SessionProvider";
import { api } from "@/lib/api";
import OutfitCard from "@/components/OutfitCard";
import type { OutfitCard as OutfitCardType } from "@/lib/types";

export default function SavedPage() {
  const { userId, isReady } = useSession();
  const [outfits, setOutfits] = useState<OutfitCardType[]>([]);
  const [skus, setSkus] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!isReady || !userId) return;
    api.getSaved(userId)
      .then(r => {
        setOutfits(r.saved_outfits as OutfitCardType[]);
        setSkus(r.saved_skus);
      })
      .catch(e => console.error("Failed to load saved:", e))
      .finally(() => setLoading(false));
  }, [isReady, userId]);

  return (
    <div className="min-h-screen pb-32">
      <header className="border-b border-ink/10 bg-cream/80 backdrop-blur-sm sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-6 md:px-12 py-3 flex items-baseline justify-between">
          <Link href="/" className="flex items-baseline gap-3">
            <span className="font-display text-xl tracking-tightest text-ink">fitcurry</span>
            <span className="text-[10px] font-mono uppercase tracking-[0.2em] text-muted hidden md:inline">
              fashion intelligence
            </span>
          </Link>
          <nav className="flex items-center gap-5 text-[11px] font-mono uppercase tracking-wider text-muted">
            <Link href="/" className="hover:text-ink">↑ All issues</Link>
          </nav>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 md:px-12">
        <section className="pt-12 pb-8 border-b border-ink/10">
          <p className="text-xs font-mono uppercase tracking-[0.2em] text-muted mb-2">
            Your wardrobe · in progress
          </p>
          <h1 className="font-display text-5xl md:text-7xl leading-[0.95] tracking-tightest text-ink">
            Saved <span className="italic font-light text-terracotta">looks</span>
          </h1>
          <p className="mt-4 max-w-xl text-muted text-sm leading-relaxed">
            Outfits you've saved. Each save also tells the stylist what you like —
            the feed adapts in the background.
          </p>
        </section>

        {loading && (
          <p className="mt-12 text-sm font-mono uppercase tracking-wider text-muted">
            loading<span className="animate-pulse">...</span>
          </p>
        )}

        {!loading && outfits.length === 0 && skus.length === 0 && (
          <div className="mt-16 max-w-md">
            <p className="font-display text-2xl text-ink">Nothing saved yet.</p>
            <p className="mt-3 text-sm text-muted">
              Tap "Save outfit" on a card or detail page. Saved looks land here, and
              every save reshapes the feed.
            </p>
            <Link
              href="/"
              className="mt-6 inline-block px-5 py-2.5 text-xs font-mono uppercase tracking-wider bg-ink text-cream hover:bg-terracotta transition-colors"
            >
              Browse the issue →
            </Link>
          </div>
        )}

        {outfits.length > 0 && (
          <section className="mt-12">
            <h2 className="font-display text-2xl text-ink mb-6">
              Outfits <span className="text-muted text-sm font-mono ml-2">({outfits.length})</span>
            </h2>
            <div className="grid grid-cols-12 gap-x-6 gap-y-12">
              {outfits.map((card, i) => (
                <div
                  key={card.outfit_id}
                  className="col-span-12 md:col-span-6 lg:col-span-4"
                >
                  <OutfitCard outfit={card} variant="compact" index={i} />
                </div>
              ))}
            </div>
          </section>
        )}

        {skus.length > 0 && (
          <section className="mt-16 border-t border-ink/10 pt-10">
            <h2 className="font-display text-2xl text-ink mb-6">
              Pieces <span className="text-muted text-sm font-mono ml-2">({skus.length})</span>
            </h2>
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-x-6 gap-y-10">
              {skus.map(sku => (
                <div key={sku.product_id} className="group">
                  <div className="aspect-[3/4] bg-sand relative overflow-hidden">
                    {sku.image_url ? (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img
                        src={sku.image_url}
                        alt={sku.title}
                        className="w-full h-full object-cover transition-transform duration-500 group-hover:scale-105"
                      />
                    ) : (
                      <div className="w-full h-full bg-sand" />
                    )}
                  </div>
                  <p className="mt-3 font-display text-base text-ink leading-tight line-clamp-2">
                    {sku.title}
                  </p>
                  {sku.brand && (
                    <p className="text-[11px] font-mono uppercase tracking-wider text-muted mt-1">
                      {sku.brand}
                    </p>
                  )}
                  <p className="mt-1 font-mono text-sm text-ink">
                    ₹{(sku.price_inr || 0).toLocaleString("en-IN")}
                  </p>
                </div>
              ))}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
