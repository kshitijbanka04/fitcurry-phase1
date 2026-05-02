"use client";

import { useState, useRef, useEffect } from "react";
import Link from "next/link";
import { useSession } from "@/components/SessionProvider";
import { api } from "@/lib/api";
import type { ChatResponse, OutfitCard, PageContext } from "@/lib/types";

const COLOR_HEX: Record<string, string> = {
  beige: "#D4C2A0", camel: "#B89970", ivory: "#EBE0CC", navy: "#1F2D4A",
  black: "#1A1815", white: "#F5F0E8", taupe: "#8E806C", cream: "#EFE6D2",
  mustard: "#C19332", maroon: "#5E1620", teal: "#2C5F5D", pink: "#D89BA8",
  rust: "#A05A2C", terracotta: "#B8462C",
};
const colorOf = (n?: string) => (n && COLOR_HEX[n.toLowerCase().trim()]) || "#C5BBA8";

interface Props {
  pageContext: PageContext;
}

interface ChatTurn {
  role: "user" | "assistant";
  text: string;
  feed?: OutfitCard[];
  intent?: any;
}

const SUGGESTIONS = [
  "wedding guest under 5k",
  "make this more office",
  "more like this but cheaper",
  "what about something for evening",
];

export default function StylistChat({ pageContext }: Props) {
  const { userId, sessionId, isReady } = useSession();
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [thinking, setThinking] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [turns, thinking]);

  const send = async (text: string) => {
    if (!text.trim() || !isReady) return;
    const userTurn: ChatTurn = { role: "user", text };
    setTurns(prev => [...prev, userTurn]);
    setInput("");
    setThinking(true);

    try {
      const resp: ChatResponse = await api.chat({
        user_id: userId,
        session_id: sessionId,
        message: text,
        page_context: pageContext,
      });
      setTurns(prev => [...prev, {
        role: "assistant",
        text: resp.assistant_message,
        feed: resp.feed,
        intent: resp.parsed_intent,
      }]);
    } catch (e) {
      setTurns(prev => [...prev, {
        role: "assistant",
        text: "Sorry, something broke on my end. Try again?",
      }]);
      console.error(e);
    } finally {
      setThinking(false);
    }
  };

  return (
    <>
      {/* Floating CTA */}
      {!open && (
        <button
          onClick={() => setOpen(true)}
          className="fixed bottom-6 right-6 z-40 group"
          aria-label="Open stylist chat"
        >
          <div className="bg-ink text-cream px-5 py-3.5 shadow-2xl flex items-center gap-3 hover:bg-terracotta transition-colors">
            <span className="font-display italic text-lg leading-none">Ask the stylist</span>
            <span className="text-xl leading-none">→</span>
          </div>
        </button>
      )}

      {/* Drawer */}
      <div
        className={`fixed inset-y-0 right-0 z-50 w-full md:w-[480px] bg-cream shadow-2xl transform transition-transform duration-300 ease-out flex flex-col ${
          open ? "translate-x-0" : "translate-x-full"
        }`}
      >
        {/* Drawer header */}
        <div className="flex items-baseline justify-between px-6 py-4 border-b border-ink/10">
          <div>
            <p className="font-display text-2xl text-ink leading-none">The Stylist</p>
            <p className="mt-1 text-[10px] font-mono uppercase tracking-[0.2em] text-muted">
              {pageContext.current_view === "outfit_detail" ? "viewing an outfit" :
               pageContext.current_view === "anchor_mode" ? "browsing similar" : "scrolling the feed"}
            </p>
          </div>
          <button onClick={() => setOpen(false)} className="text-muted hover:text-ink text-xl">
            ×
          </button>
        </div>

        {/* Messages */}
        <div ref={scrollRef} className="flex-1 overflow-y-auto px-6 py-5 space-y-5">
          {turns.length === 0 && !thinking && (
            <div className="text-sm text-muted leading-relaxed">
              <p className="mb-3">
                Tell me what you&apos;re looking for. I can see what you&apos;re scrolling, so
                you can say &quot;make this more office&quot; or &quot;something cheaper but similar&quot;
                and I&apos;ll get it.
              </p>
              <div className="mt-5 space-y-2">
                <p className="text-[10px] font-mono uppercase tracking-wider text-muted/70">
                  Try
                </p>
                {SUGGESTIONS.map(s => (
                  <button
                    key={s}
                    onClick={() => send(s)}
                    className="block w-full text-left text-sm text-ink hover:text-terracotta transition-colors py-1 italic"
                  >
                    &ldquo;{s}&rdquo;
                  </button>
                ))}
              </div>
            </div>
          )}

          {turns.map((t, i) => (
            <div key={i} className={t.role === "user" ? "" : ""}>
              {t.role === "user" ? (
                <div className="flex justify-end">
                  <div className="bg-ink text-cream px-4 py-2 max-w-[85%] text-sm">
                    {t.text}
                  </div>
                </div>
              ) : (
                <div className="space-y-4">
                  <p className="font-display text-lg text-ink leading-snug">
                    {t.text}
                  </p>
                  {t.intent && Object.values(t.intent).some((v: any) => v && (Array.isArray(v) ? v.length : true)) && (
                    <div className="text-[10px] font-mono uppercase tracking-wider text-muted">
                      heard:
                      {t.intent.occasion && ` ${t.intent.occasion}`}
                      {t.intent.price_max && ` · under ₹${t.intent.price_max.toLocaleString("en-IN")}`}
                      {t.intent.aesthetic?.length > 0 && ` · ${t.intent.aesthetic.join(", ")}`}
                    </div>
                  )}
                  {t.feed && t.feed.length > 0 && (
                    <div className="grid grid-cols-2 gap-3">
                      {t.feed.slice(0, 4).map(o => {
                        const previewSkus = o.preview_skus ?? [];
                        const heroImg = previewSkus.find(s => s.image_url)?.image_url;
                        return (
                        <Link
                          key={o.outfit_id}
                          href={`/outfit/${o.outfit_id}`}
                          className="group block"
                          onClick={() => setOpen(false)}
                        >
                          <div className="aspect-[3/4] bg-sand relative overflow-hidden">
                            {heroImg ? (
                              <img
                                /* eslint-disable-next-line @next/next/no-img-element */
                                src={heroImg}
                                alt={o.title}
                                className="w-full h-full object-cover"
                              />
                            ) : (
                              <div className="w-full h-full flex">
                                {previewSkus.slice(0, 4).map(s => (
                                  <div
                                    key={s.product_id}
                                    className="flex-1"
                                    style={{ background: colorOf(s.color_hex) }}
                                  />
                                ))}
                              </div>
                            )}
                          </div>
                          <p className="mt-2 font-display text-sm text-ink leading-tight line-clamp-2">
                            {o.title}
                          </p>
                          <p className="text-[11px] font-mono text-muted mt-0.5">
                            ₹{o.total_price_inr.toLocaleString("en-IN")}
                          </p>
                        </Link>
                        );
                      })}
                    </div>
                  )}
                  {t.feed && t.feed.length > 0 && (
                    <Link
                      href={`/anchor/${t.feed[0].outfit_id}`}
                      onClick={() => setOpen(false)}
                      className="inline-block text-xs font-mono uppercase tracking-wider text-terracotta hover:text-terracottaDark"
                    >
                      Show more like the top one →
                    </Link>
                  )}
                </div>
              )}
            </div>
          ))}

          {thinking && (
            <div className="font-display text-lg italic text-muted">
              thinking
              <span className="animate-pulse">...</span>
            </div>
          )}
        </div>

        {/* Input */}
        <form
          onSubmit={(e) => { e.preventDefault(); send(input); }}
          className="border-t border-ink/10 p-4 flex gap-2"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Tell me what you want..."
            className="flex-1 bg-transparent border-0 border-b border-ink/20 focus:border-terracotta focus:outline-none px-2 py-2 text-sm text-ink placeholder:text-muted"
            disabled={thinking}
          />
          <button
            type="submit"
            disabled={!input.trim() || thinking}
            className="bg-ink text-cream px-4 text-xs font-mono uppercase tracking-wider hover:bg-terracotta disabled:bg-muted disabled:cursor-not-allowed transition-colors"
          >
            Ask
          </button>
        </form>
      </div>

      {/* Backdrop */}
      {open && (
        <div
          onClick={() => setOpen(false)}
          className="fixed inset-0 z-40 bg-ink/30 backdrop-blur-[2px] transition-opacity md:hidden"
        />
      )}
    </>
  );
}
