import { useState, type FormEvent, type KeyboardEvent } from "react";

interface Props {
  onSend: (question: string) => void;
  busy: boolean;
  offline: boolean;
}

export function Composer({ onSend, busy, offline }: Props) {
  const [text, setText] = useState("");
  const canSend = text.trim().length > 0 && !busy && !offline;

  function submit(e?: FormEvent) {
    e?.preventDefault();
    if (!canSend) return;
    onSend(text.trim());
    setText("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={submit} className="space-y-1.5">
      <div className="flex items-end gap-2">
        <label htmlFor="question" className="sr-only">
          Your question
        </label>
        <textarea
          id="question"
          rows={2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={onKeyDown}
          disabled={busy}
          placeholder="Ask a question about invoices, employees or procurement…"
          aria-describedby="composer-hint"
          className="min-h-[3rem] flex-1 resize-y rounded-xl border border-slate-300 bg-white px-3 py-2 shadow-sm text-slate-900 placeholder:text-slate-500 focus-visible:border-teal-700 focus-visible:outline-2 focus-visible:outline-teal-700 disabled:bg-slate-100"
        />
        <button
          type="submit"
          disabled={!canSend}
          className="rounded-xl bg-teal-700 px-5 py-3 font-semibold text-white shadow-sm hover:bg-teal-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700 disabled:cursor-not-allowed disabled:bg-slate-400"
        >
          {busy ? "Sending…" : "Send"}
        </button>
      </div>
      <p id="composer-hint" className="text-xs text-slate-600">
        {offline
          ? "The backend is offline: questions cannot be sent until it is reachable again."
          : "Enter sends, Shift+Enter adds a line. Each question is answered on its own (no conversation memory)."}
      </p>
    </form>
  );
}
