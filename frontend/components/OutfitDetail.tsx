"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useSession } from "@/components/SessionProvider";
import { api } from "@/lib/api";
import type { OutfitDetail } from "@/lib/types";
import StylistChat from "@/components/StylistChat";

const COLOR_HEX: Record<string, string> = {
  beige: "#D4C2A0", camel: "#B89970", ivory: "#EBE0CC", navy: "#1F2D4A",
  black: "#1A1815", white: "#F5F0E8", taupe: "#8E806C", grey: "#8C8782",
  cream: "#EFE6D2", sage: "#9DAA8E", mustard: "#C19332", maroon: "#5E1620",
  teal: "#2C5F5D", pink: "#D89BA8", lilac: "#C4A4C8", silver: "#BCB7A9",
  rust: "#A05A2C", terracotta: "#B8462C", lavender: "#B7A5C4", gold: "#B69049",
};
const colorOf = (n?: string) => (n && COLOR_HEX[n.toLowerCase().trim()]) || "#C5BBA8";

interface Props { outfitId: string; }

export default function OutfitDetailClient({ outfitId }: Props) {
  const { userId, sessionId, isReady } = useSession();
  const [outfit, setOutfit] = useState<OutfitDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (!isReady) return;
    (async () => {
      try {
        setLoading(true);
        const o = await api.getOutfit(outfitId);
        setOutfit(o);
      } catch (e) {
        console.error(e);
      } finally {
        setLoading(false);
      }
    })();
  }, [outfitId, isReady]);

  const handleSave = async () => {
    if (!outfit) return;
    try {
      await api.emitEvent({
        user_id: userId, session_id: sessionId,
        event_type: "save_outfit", target_type: "outfit", target_id: outfit.outfit_id,
      });
      setSaved(true);
    } catch (e) { console.error(e); }
  };

  if (!isReady || loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-xs font-mono uppercase tracking-[0.2em] text-muted">
          loading outfit<span className="animate-pulse">...</span>
        </div>
      </div>
    );
  }
  if (!outfit) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-center">
          <p className="font-display text-2xl text-ink mb-2">Couldn&apos;t load this outfit.</p>
          <Link href="/" className="text-sm font-mono text-terracotta hover:underline">← back</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen pb-32">
      {/* Slim masthead */}
      <header className="border-b border-ink/10 bg-cream/80 backdrop-blur-sm sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-6 md:px-12 py-3 flex items-baseline justify-between">
          <Link href="/" className="font-display text-xl tracking-tightest text-ink">
            fitcurry
          </Link>
          <Link href="/" className="text-[11px] font-mono uppercase tracking-wider text-muted hover:text-ink">
            ↑ All issues
          </Link>
        </div>
      </header>

      <main className="max-w-7xl mx-auto px-6 md:px-12 pt-12">
        {/* Editorial header */}
        <div className="grid grid-cols-12 gap-8 mb-12">
          <div className="col-span-12 md:col-span-7">
            <p className="text-xs font-mono uppercase tracking-[0.2em] text-muted mb-3">
              {outfit.archetype?.replace(/_/g, " ") || "outfit"} · {outfit.n_items} pieces
            </p>
            <h1 className="font-display text-5xl md:text-6xl leading-[0.95] tracking-tightest text-ink text-balance">
              {outfit.title}
            </h1>
            {outfit.description && (
              <p className="mt-4 text-muted text-lg leading-relaxed max-w-xl">
                {outfit.description}
              </p>
            )}
            <div className="mt-6 flex items-baseline gap-4">
              <span className="font-mono text-2xl text-ink">
                ₹{outfit.total_price_inr.toLocaleString("en-IN")}
              </span>
              <span className="text-xs text-muted">total cost</span>
            </div>

            {/* Actions */}
            <div className="mt-8 flex flex-wrap gap-3">
              <button
                onClick={handleSave}
                disabled={saved}
                className={`px-5 py-2.5 text-sm font-mono uppercase tracking-wider transition-colors ${
                  saved
                    ? "bg-ink/10 text-muted cursor-default"
                    : "bg-ink text-cream hover:bg-terracotta"
                }`}
              >
                {saved ? "✓ Saved" : "Save outfit"}
              </button>
              <Link
                href={`/anchor/${outfit.outfit_id}`}
                className="px-5 py-2.5 text-sm font-mono uppercase tracking-wider border border-ink text-ink hover:bg-ink hover:text-cream transition-colors"
              >
                More like this →
              </Link>
            </div>
          </div>

          {/* Hero placeholder */}
          <div className="col-span-12 md:col-span-5">
            <HeroComposition skus={outfit.preview_skus || []} />
          </div>
        </div>

        {/* Constituent SKUs grid */}
        <section className="border-t border-ink/10 pt-10">
          <h2 className="font-display text-3xl text-ink mb-6">The pieces</h2>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-x-6 gap-y-10">
            {outfit.full_skus?.map((sku) => (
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
                    <div
                      className="w-full h-full"
                      style={{ background: colorOf(sku.tag_fingerprint?.color_family?.[0]) }}
                    />
                  )}
                  <div className="absolute top-2 left-2">
                    <span className="text-[9px] font-mono uppercase tracking-wider bg-cream/85 px-1.5 py-0.5 text-ink">
                      {sku.tag_fingerprint?.slot || "item"}
                    </span>
                  </div>
                </div>
                <div className="pt-3">
                  <p className="font-display text-base text-ink leading-tight">{sku.title}</p>
                  {sku.brand && (
                    <p className="mt-0.5 text-[11px] font-mono uppercase tracking-wider text-muted">
                      {sku.brand}
                    </p>
                  )}
                  <p className="mt-1 font-mono text-sm text-ink">
                    ₹{sku.price_inr.toLocaleString("en-IN")}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </section>
      </main>

      <StylistChat
        pageContext={{
          focused_outfit_id: outfit.outfit_id,
          visible_outfit_ids: [outfit.outfit_id],
          current_view: "outfit_detail",
        }}
      />
    </div>
  );
}

function HeroComposition({ skus }: { skus: any[] }) {
  if (!skus.length) return <div className="aspect-[4/5] bg-sand" />;
  const hasImages = skus.some(s => s.image_url);
  if (hasImages) {
    return (
      <div className="aspect-[4/5] bg-sand relative overflow-hidden">
        {skus.slice(0, 1).map((s) => s.image_url && (
          /* eslint-disable-next-line @next/next/no-img-element */
          <img key={s.product_id} src={s.image_url} alt={s.title} className="w-full h-full object-cover" />
        ))}
      </div>
    );
  }
  return (
    <div className="aspect-[4/5] bg-sand flex relative">
      {skus.slice(0, 4).map((s) => (
        <div key={s.product_id} className="flex-1" style={{ background: colorOf(s.color_hex) }} />
      ))}
      <div className="absolute inset-0 grain pointer-events-none" />
    </div>
  );
}
