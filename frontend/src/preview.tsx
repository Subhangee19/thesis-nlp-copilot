/**
 * Dev-only preview (npx vite, then /preview.html?state=empty|answer|panel):
 * renders the UI with fixture responses, without a backend or API calls.
 * Used for the screenshots; not part of the production build (vite builds
 * index.html only).
 */
import { StrictMode, useEffect } from "react";
import { createRoot } from "react-dom/client";
import { AppView } from "./AppView";
import type { Message } from "./components/ChatMessage";
import { tableAnswer } from "./test/fixtures";
import "./index.css";

const dataset = {
  dataset: "data-v2",
  sha256: "f594f86ba607dd4481f7e3eb07a58975d0c843af8f2af865080db186eaa7ab05",
  departments: 9,
  employees: 150,
  invoices: 602,
  procurement_costs: 396,
};

const state = new URLSearchParams(location.search).get("state") ?? "empty";
const messages: Message[] =
  state === "empty"
    ? []
    : [
        { id: 1, role: "user", text: tableAnswer.question },
        { id: 2, role: "assistant", response: tableAnswer },
      ];

function Preview() {
  useEffect(() => {
    if (state === "panel") {
      const d = document.querySelector("article details") as HTMLDetailsElement | null;
      if (d) {
        d.open = true;
        d.scrollIntoView({ block: "start" });
      }
    }
  }, []);
  return (
    <AppView
      health="online"
      dataset={dataset}
      model={state === "empty" ? null : tableAnswer.model}
      messages={messages}
      busy={false}
      onAsk={() => undefined}
    />
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Preview />
  </StrictMode>,
);
