import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { TopicVersionMap } from "../types";

interface LiveUpdatesState {
  connected: boolean;
  topics: TopicVersionMap;
  lastEventAt: string | null;
}

export function useLiveUpdates(): LiveUpdatesState {
  const [connected, setConnected] = useState(false);
  const [topics, setTopics] = useState<TopicVersionMap>({});
  const [lastEventAt, setLastEventAt] = useState<string | null>(null);
  const connectedRef = useRef(false);

  useEffect(() => {
    connectedRef.current = connected;
  }, [connected]);

  useEffect(() => {
    let es: EventSource | null = null;
    let disposed = false;

    const syncFromConfig = async () => {
      try {
        const cfg = await api.getSystemConfig();
        if (disposed) return;
        setTopics((prev) => ({ ...prev, ...(cfg.topics || {}) }));
      } catch {
        // Ignore transient fallback errors
      }
    };

    if (typeof EventSource !== "undefined") {
      es = new EventSource("/api/stream/events");
      es.onopen = () => {
        if (!disposed) setConnected(true);
      };
      es.onerror = () => {
        if (!disposed) setConnected(false);
      };
      es.addEventListener("init", (ev) => {
        if (disposed) return;
        try {
          const parsed = JSON.parse((ev as MessageEvent).data) as {
            topics?: TopicVersionMap;
          };
          if (parsed.topics) {
            setTopics((prev) => ({ ...prev, ...parsed.topics }));
          }
          setConnected(true);
        } catch {
          // ignore malformed event
        }
      });
      es.addEventListener("update", (ev) => {
        if (disposed) return;
        try {
          const parsed = JSON.parse((ev as MessageEvent).data) as {
            topic?: string;
            version?: number;
            updated_at?: string;
            meta?: Record<string, unknown>;
          };
          if (!parsed.topic || typeof parsed.version !== "number") return;
          const topicKey = parsed.topic;
          setTopics((prev) => ({
            ...prev,
            [topicKey]: {
              version: parsed.version as number,
              updated_at: parsed.updated_at || new Date().toISOString(),
              meta: parsed.meta || {},
            },
          }));
          setLastEventAt(parsed.updated_at || new Date().toISOString());
          setConnected(true);
        } catch {
          // ignore malformed event
        }
      });
    }

    const fallbackTimer = window.setInterval(() => {
      if (!connectedRef.current && !document.hidden) {
        void syncFromConfig();
      }
    }, 60_000);

    const onVisibility = () => {
      if (!document.hidden && !connectedRef.current) {
        void syncFromConfig();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
      disposed = true;
      window.clearInterval(fallbackTimer);
      document.removeEventListener("visibilitychange", onVisibility);
      es?.close();
    };
  }, []);

  return { connected, topics, lastEventAt };
}
