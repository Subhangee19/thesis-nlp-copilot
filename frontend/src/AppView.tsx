import type { RefObject } from "react";
import type { SafeDataset } from "./lib/dataset";
import { ChatMessage, type Message } from "./components/ChatMessage";
import { Composer } from "./components/Composer";
import { Sidebar } from "./components/Sidebar";
import type { HealthState } from "./components/StatusCard";
import { WelcomeState } from "./components/WelcomeState";

export interface AppViewProps {
  health: HealthState;
  dataset: SafeDataset | null;
  model: string | null;
  messages: Message[];
  busy: boolean;
  onAsk: (question: string) => void;
  endRef?: RefObject<HTMLDivElement | null>;
}

/** Presentational shell: sidebar (status, examples) and the chat column. */
export function AppView({ health, dataset, model, messages, busy, onAsk, endRef }: AppViewProps) {
  const offline = health === "offline";
  const empty = messages.length === 0 && !busy;
  return (
    <div className="min-h-screen bg-slate-50 lg:grid lg:h-screen lg:grid-cols-[300px_minmax(0,1fr)] lg:overflow-hidden">
      <Sidebar health={health} model={model} dataset={dataset} onPick={onAsk} disabled={busy || offline} />

      <div className="flex min-h-[70vh] flex-col lg:h-screen lg:min-h-0">
        <main className="flex-1 px-4 py-4 sm:px-8 lg:overflow-y-auto">
          {empty && <WelcomeState onPick={onAsk} disabled={offline} />}
          <section aria-label="Conversation" className="mx-auto w-full max-w-4xl">
            <ol className="space-y-5" aria-live="polite" aria-relevant="additions" aria-busy={busy}>
              {messages.map((m) => (
                <ChatMessage key={m.id} message={m} onRetry={onAsk} />
              ))}
              {busy && (
                <li className="flex gap-3" aria-label="Waiting for the answer">
                  <span className="mt-1 h-8 w-8 shrink-0 rounded-lg bg-teal-700/15" aria-hidden="true" />
                  <div className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-3 text-slate-700 shadow-sm">
                    <span className="h-2 w-2 animate-pulse rounded-full bg-teal-700" aria-hidden="true" />
                    Thinking… (calling tools and checking the answer)
                  </div>
                </li>
              )}
            </ol>
            <div ref={endRef} />
          </section>
        </main>

        <footer className="sticky bottom-0 border-t border-slate-200 bg-white/95 px-4 py-3 backdrop-blur sm:px-8">
          <div className="mx-auto w-full max-w-4xl">
            <Composer onSend={onAsk} busy={busy} offline={offline} />
          </div>
        </footer>
      </div>
    </div>
  );
}
