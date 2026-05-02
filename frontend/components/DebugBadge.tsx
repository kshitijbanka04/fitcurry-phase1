"use client";

import { useState } from "react";
import type { FeedMetadata } from "@/lib/types";

export default function DebugBadge({ metadata }: { metadata: FeedMetadata }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="fixed bottom-6 left-6 z-30 select-none">
      <button
        onClick={() => setOpen(!open)}
        className="bg-ink/90 backdrop-blur-sm text-cream/90 px-3 py-1.5 text-[10px] font-mono uppercase tracking-wider hover:bg-ink transition-colors"
      >
        {open ? "▾" : "▸"} {metadata.active_strategy}
        <span className="ml-2 text-cream/60">conf {metadata.user_confidence.toFixed(2)}</span>
      </button>

      {open && (
        <div className="mt-2 bg-ink/90 backdrop-blur-sm text-cream/90 p-4 max-w-xs text-[11px] font-mono space-y-2">
          <div>
            <div className="text-cream/50 uppercase tracking-wider text-[9px] mb-0.5">strategy</div>
            <div>{metadata.active_strategy}</div>
          </div>
          <div className="grid grid-cols-2 gap-3 pt-1">
            <div>
              <div className="text-cream/50 uppercase tracking-wider text-[9px] mb-0.5">confidence</div>
              <div>{metadata.user_confidence.toFixed(3)}</div>
            </div>
            <div>
              <div className="text-cream/50 uppercase tracking-wider text-[9px] mb-0.5">explore</div>
              <div>{(metadata.exploration_share * 100).toFixed(0)}%</div>
            </div>
          </div>
          <div className="pt-2 border-t border-cream/15">
            <div className="text-cream/50 uppercase tracking-wider text-[9px] mb-1">archetype mix</div>
            <div className="space-y-0.5">
              {Object.entries(metadata.archetype_mix)
                .sort((a, b) => b[1] - a[1])
                .map(([k, v]) => (
                  <div key={k} className="flex justify-between gap-3">
                    <span className="text-cream/80">{k.replace(/_/g, " ")}</span>
                    <span>{v}</span>
                  </div>
                ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
