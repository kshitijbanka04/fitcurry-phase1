"use client";

import {
  createContext, useContext, useEffect, useState, useCallback,
} from "react";
import { api } from "@/lib/api";

interface Session {
  userId: string;
  sessionId: string;
  isReady: boolean;
  resetSession: () => Promise<void>;
}

const SessionContext = createContext<Session | null>(null);

const STORAGE_KEY = "fitcurry_session_v1";

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [userId, setUserId] = useState<string>("");
  const [sessionId, setSessionId] = useState<string>("");
  const [isReady, setIsReady] = useState(false);

  const bootstrap = useCallback(async () => {
    // Heuristic context — in real life this comes from referrer + UA + geo
    const hour = new Date().getHours();
    const weekday = new Date().getDay();
    const context = {
      demographic: { age_band: "25-34", gender: "female" },
      geo: { city: "Bangalore", tier: 1, climate: "mild" },
      device_class: "premium",
      session_time: { hour, weekday },
      campaign_creative_tags: {
        aesthetic: ["minimalist"],
        occasion: ["casual", "work"],
      },
    };
    try {
      const resp = await api.startSession(context);
      setUserId(resp.user_id);
      setSessionId(resp.session_id);
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ userId: resp.user_id, sessionId: resp.session_id })
      );
      setIsReady(true);
    } catch (e) {
      console.error("Failed to bootstrap session:", e);
      // retry once after a moment
      setTimeout(bootstrap, 2000);
    }
  }, []);

  useEffect(() => {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored) {
      try {
        const { userId, sessionId } = JSON.parse(stored);
        if (userId && sessionId) {
          // Validate the user still exists on the backend (backend keeps state in
          // process memory, so a restart wipes everyone). If gone, drop and re-bootstrap.
          api.refine(userId)
            .then(() => {
              setUserId(userId);
              setSessionId(sessionId);
              setIsReady(true);
            })
            .catch(() => {
              localStorage.removeItem(STORAGE_KEY);
              bootstrap();
            });
          return;
        }
      } catch {}
    }
    bootstrap();
  }, [bootstrap]);

  const resetSession = useCallback(async () => {
    localStorage.removeItem(STORAGE_KEY);
    setIsReady(false);
    setUserId("");
    setSessionId("");
    await bootstrap();
  }, [bootstrap]);

  return (
    <SessionContext.Provider value={{ userId, sessionId, isReady, resetSession }}>
      {children}
    </SessionContext.Provider>
  );
}

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) throw new Error("useSession must be used inside SessionProvider");
  return ctx;
}
