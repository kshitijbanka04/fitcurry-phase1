"use client";

import Link from "next/link";
import type { OutfitCard as OutfitCardType } from "@/lib/types";

const COLOR_NAME_TO_HEX: Record<string, string> = {
  beige: "#D4C2A0", camel: "#B89970", ivory: "#EBE0CC", navy: "#1F2D4A",
  black: "#1A1815", white: "#F5F0E8", taupe: "#8E806C", grey: "#8C8782",
  cream: "#EFE6D2", sage: "#9DAA8E", mustard: "#C19332", maroon: "#5E1620",
  teal: "#2C5F5D", pink: "#D89BA8", lilac: "#C4A4C8", silver: "#BCB7A9",
  rust: "#A05A2C", terracotta: "#B8462C", lavender: "#B7A5C4", green: "#5C7A4F",
  red: "#9A2A1F", olive: "#6B7340", gold: "#B69049", "baby blue": "#A8C5E0",
  "sky-blue": "#B4CFE3", "sky blue": "#B4CFE3", ochre: "#B0793A",
};

function colorOf(name?: string): string {
  if (!name) return "#C5BBA8";
  const n = name.toLowerCase().trim();
  return COLOR_NAME_TO_HEX[n] || "#C5BBA8";
}

interface Props {
  outfit: OutfitCardType;
  variant?: "hero" | "standard" | "compact";
  index?: number;
  onSave?: (outfit: OutfitCardType) => void;
  onDismiss?: (outfit: OutfitCardType) => void;
}

export default function OutfitCard({ outfit, variant = "standard", index = 0, onSave, onDismiss }: Props) {
  // Defensive: chat / anchor responses can occasionally come through with a
  // missing preview_skus. Never index into undefined.
  const previewSkus = outfit.preview_skus ?? [];
  const archetypeLabel = (outfit.archetype || "").replace(/_/g, " ");

  const aspectClass = variant === "hero" ? "aspect-[4/5]" : "aspect-[3/4]";

  return (
    <article
      className="group animate-slide-up"
      style={{ animationDelay: `${Math.min(index * 60, 480)}ms` }}
    >
      <Link href={`/outfit/${outfit.outfit_id}`} className="block">
        {/* Editorial composition frame */}
        <div className={`relative ${aspectClass} overflow-hidden bg-cream`}>
          <OutfitComposition skus={previewSkus} />

          {/* Magazine-style overlays */}
          <div className="absolute top-3 left-3 z-10">
            {archetypeLabel && (
              <span className="inline-block bg-cream/90 px-2 py-1 text-[10px] font-mono uppercase tracking-[0.18em] text-ink">
                {archetypeLabel}
              </span>
            )}
          </div>
          <div className="absolute top-3 right-3 z-10 text-right">
            <span className="block text-[10px] font-mono text-ink/70 bg-cream/80 px-1.5 py-0.5">
              N°{String(index + 1).padStart(2, "0")}
            </span>
          </div>

          {/* hover tint */}
          <div className="absolute inset-0 bg-ink/0 group-hover:bg-ink/5 transition-colors duration-500 pointer-events-none" />
        </div>

        {/* Title block */}
        <div className="pt-4 pb-1">
          <h3 className={`font-display ${variant === "hero" ? "text-3xl md:text-4xl" : "text-xl md:text-2xl"} leading-[1.05] tracking-tightest text-ink text-balance`}>
            {outfit.title}
          </h3>
          <p className="mt-2 text-xs text-muted line-clamp-2">
            {previewSkus.slice(0, 3).map(s => s.title).filter(Boolean).join(" · ")}
          </p>
          <div className="mt-2 flex items-baseline gap-3">
            <span className="font-mono text-sm text-ink">
              ₹{(outfit.total_price_inr ?? 0).toLocaleString("en-IN")}
            </span>
            <span className="text-[11px] text-muted">
              {outfit.n_items ?? previewSkus.length} pieces
            </span>
          </div>
        </div>
      </Link>

      {/* Action row */}
      {(onSave || onDismiss) && (
        <div className="flex gap-2 pt-2">
          {onSave && (
            <button
              onClick={() => onSave(outfit)}
              className="text-[11px] font-mono uppercase tracking-wider px-3 py-1.5 border border-ink/20 hover:bg-ink hover:text-cream transition-colors"
            >
              Save
            </button>
          )}
          {onDismiss && (
            <button
              onClick={() => onDismiss(outfit)}
              className="text-[11px] font-mono uppercase tracking-wider px-3 py-1.5 border border-ink/20 hover:bg-ink/5 transition-colors"
            >
              Skip
            </button>
          )}
        </div>
      )}
    </article>
  );
}

type PreviewSku = NonNullable<OutfitCardType["preview_skus"]>[number];

/**
 * Editorial composition. Each SKU is its own framed cell with a thin cream gutter
 * between cells — no overlapping, no shadows. Layout adapts to SKU count:
 *   1 sku  → full bleed
 *   2 skus → 50/50 split
 *   3 skus → feature-on-left + 2 stacked on right (magazine "story + sidebar")
 *   4+     → 2x2 grid showing the first four
 */
function OutfitComposition({ skus }: { skus: PreviewSku[] }) {
  const slice = skus.slice(0, 4);
  const n = slice.length;

  if (n === 0) {
    return <div className="absolute inset-0 bg-sand" />;
  }

  if (n === 1) {
    return <Frame sku={slice[0]} className="absolute inset-0" />;
  }

  if (n === 2) {
    return (
      <div className="absolute inset-0 grid grid-cols-2 gap-1 bg-cream">
        <Frame sku={slice[0]} />
        <Frame sku={slice[1]} />
      </div>
    );
  }

  if (n === 3) {
    return (
      <div className="absolute inset-0 grid grid-cols-3 grid-rows-2 gap-1 bg-cream">
        <Frame sku={slice[0]} className="col-span-2 row-span-2" />
        <Frame sku={slice[1]} />
        <Frame sku={slice[2]} />
      </div>
    );
  }

  // 4 skus
  return (
    <div className="absolute inset-0 grid grid-cols-2 grid-rows-2 gap-1 bg-cream">
      {slice.map(s => <Frame key={s.product_id} sku={s} />)}
    </div>
  );
}

function Frame({ sku, className = "" }: { sku: PreviewSku; className?: string }) {
  const fallback = colorOf(sku.color_hex);
  return (
    <div className={`relative overflow-hidden ${className}`} style={{ background: fallback }}>
      {sku.image_url ? (
        /* eslint-disable-next-line @next/next/no-img-element */
        <img
          src={sku.image_url}
          alt={sku.title}
          loading="lazy"
          className="absolute inset-0 w-full h-full object-cover transition-transform duration-[800ms] group-hover:scale-[1.04]"
        />
      ) : (
        <span className="absolute bottom-2 left-2 text-[9px] font-mono uppercase tracking-wider text-cream/85 mix-blend-difference">
          {sku.slot || ""}
        </span>
      )}
    </div>
  );
}

