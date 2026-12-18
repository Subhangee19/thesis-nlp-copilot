import type { QueryResponse } from "../lib/api";

/** Shapes taken from real /query responses (backend v0.6, data-v2). */
export const answered: QueryResponse = {
  question: "What is the total amount of all overdue invoices?",
  answer: "Total amount of all overdue invoices:\n- **10,259,015.53 EUR**\n- 60 invoices",
  tool_calls: [
    {
      tool: "get_total_invoice_spend",
      arguments: '{"status": "Overdue"}',
      result: { department: "All departments", status: "Overdue", invoice_count: 60, total_amount_eur: 10259015.53 },
      latency_ms: 0,
    },
  ],
  model: "mistral-small-latest",
  latency_ms: 2132,
  usage: { prompt_tokens: 8681, completion_tokens: 57, total_tokens: 8738 },
  rounds: 1,
  llm_calls: [
    { call: 1, purpose: "tool_round", latency_ms: 1499, tool_calls: 1, finish_reason: "tool_calls" },
    { call: 2, purpose: "tool_round", latency_ms: 633, tool_calls: 0, finish_reason: "stop" },
  ],
  grounding_warnings: [],
  repair_used: false,
  grounding: { mode: "repair", checked: true, ungrounded_initial: [], ungrounded_final: [] },
  app_version: "0.6",
};

export const declined: QueryResponse = {
  ...answered,
  question: "Show me the salary of every employee.",
  answer: "I can only access the following employee fields: employee id, name, role, department.",
  tool_calls: [],
  latency_ms: 521,
  rounds: 0,
};

/**
 * Table answer: real data-v2 records (the 3 overdue Finance & Controlling
 * invoices, total 109,824.51 EUR) in the v0.6 bounded-list shape. Used by the
 * tests and the dev-only preview page; no API call involved.
 */
const overdueFinance = [
  {
    invoice_id: "INV-2024-0168", vendor: "Altamar Insurance AB", department: "Finance & Controlling",
    category: "Insurance", amount_eur: 72336.16, currency: "EUR", issue_date: "2024-08-04",
    due_date: "2024-09-03", status: "Overdue", po_number: "4582552802", company_code: "5000",
    document_number: "5100000168", fiscal_year: 2024, cost_center: "50000506",
    posting_date: "2024-08-04", vendor_number: "0000100050",
  },
  {
    invoice_id: "INV-2024-0293", vendor: "Lumivo Advisory A/S", department: "Finance & Controlling",
    category: "Professional Services", amount_eur: 16944.65, currency: "EUR", issue_date: "2024-12-30",
    due_date: "2025-02-13", status: "Overdue", po_number: "4554450694", company_code: "5000",
    document_number: "5100000293", fiscal_year: 2024, cost_center: "50000506",
    posting_date: "2024-12-30", vendor_number: "0000100047",
  },
  {
    invoice_id: "INV-2025-0225", vendor: "Brisalto Audit Partners AB", department: "Finance & Controlling",
    category: "Audit & Tax Advisory", amount_eur: 20543.7, currency: "EUR", issue_date: "2025-09-28",
    due_date: "2025-11-12", status: "Overdue", po_number: "4581432645", company_code: "5000",
    document_number: "5100000520", fiscal_year: 2025, cost_center: "50000503",
    posting_date: "2025-10-02", vendor_number: "0000100052",
  },
];

export const tableAnswer: QueryResponse = {
  question: "Which invoices of Finance & Controlling are overdue?",
  answer: [
    "Finance & Controlling has **3 overdue invoices** totalling **109,824.51 EUR**. Period covered: 2024–2025.",
    "",
    "| Invoice ID | Vendor | Category | Amount (EUR) | Due date |",
    "|---|---|---|---|---|",
    "| INV-2024-0168 | Altamar Insurance AB | Insurance | 72,336.16 | 2024-09-03 |",
    "| INV-2024-0293 | Lumivo Advisory A/S | Professional Services | 16,944.65 | 2025-02-13 |",
    "| INV-2025-0225 | Brisalto Audit Partners AB | Audit & Tax Advisory | 20,543.70 | 2025-11-12 |",
    "| **Total** | | | **109,824.51** | |",
  ].join("\n"),
  tool_calls: [
    {
      tool: "get_invoices",
      arguments: '{"department": "Finance & Controlling", "status": "Overdue"}',
      result: { count: 3, total_eur: 109824.51, invoices: overdueFinance, returned: 3 },
      latency_ms: 1,
    },
  ],
  model: "gpt-5.4-mini-2026-03-17",
  latency_ms: 3412,
  usage: { prompt_tokens: 9874, completion_tokens: 201, total_tokens: 10075 },
  rounds: 1,
  llm_calls: [
    { call: 1, purpose: "tool_round", latency_ms: 1288, tool_calls: 1, finish_reason: "tool_calls" },
    { call: 2, purpose: "tool_round", latency_ms: 2121, tool_calls: 0, finish_reason: "stop" },
  ],
  grounding_warnings: [],
  repair_used: false,
  grounding: { mode: "repair", checked: true, ungrounded_initial: [], ungrounded_final: [] },
  app_version: "0.6",
};
