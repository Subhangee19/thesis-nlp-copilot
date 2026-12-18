import { useCallback, useEffect, useRef, useState } from "react";
import { fetchDataset, fetchHealth, postQuery } from "./lib/api";
import type { SafeDataset } from "./lib/dataset";
import type { Message } from "./components/ChatMessage";
import type { HealthState } from "./components/StatusCard";
import { AppView } from "./AppView";

export { NAME_DISCLAIMER } from "./lib/brand";

export const HEALTH_POLL_MS = 15_000;

export default function App() {
  const [health, setHealth] = useState<HealthState>("checking");
  const [dataset, setDataset] = useState<SafeDataset | null>(null);
  const [model, setModel] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const nextId = useRef(1);
  const endRef = useRef<HTMLDivElement>(null);

  const checkHealth = useCallback(async () => {
    const ok = await fetchHealth();
    setHealth(ok ? "online" : "offline");
    if (ok) {
      const d = await fetchDataset();
      if (d) setDataset(d);
    }
  }, []);

  useEffect(() => {
    void checkHealth();
    const timer = setInterval(() => void checkHealth(), HEALTH_POLL_MS);
    return () => clearInterval(timer);
  }, [checkHealth]);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const ask = useCallback(
    async (question: string) => {
      if (busy) return;
      setBusy(true);
      setMessages((m) => [...m, { id: nextId.current++, role: "user", text: question }]);
      const result = await postQuery(question);
      if (result.ok) {
        setModel(result.data.model);
        setHealth("online");
        setMessages((m) => [...m, { id: nextId.current++, role: "assistant", response: result.data }]);
      } else {
        setMessages((m) => [...m, { id: nextId.current++, role: "error", text: result.error, question }]);
        void checkHealth();
      }
      setBusy(false);
    },
    [busy, checkHealth],
  );

  return (
    <AppView
      health={health}
      dataset={dataset}
      model={model}
      messages={messages}
      busy={busy}
      onAsk={(q) => void ask(q)}
      endRef={endRef}
    />
  );
}
