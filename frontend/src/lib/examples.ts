/** Example questions, verbatim from benchmark/benchmark.json (checked by lib.test.ts). */
export interface Example {
  id: string;
  /** Sidebar group. */
  label: string;
  question: string;
}

export const EXAMPLES: Example[] = [
  { id: "hr_lookup_01", label: "HR", question: "Who is the head of Wind Development?" },
  { id: "finance_invoices_01", label: "Invoices", question: "Which invoices of Finance & Controlling are overdue?" },
  {
    id: "procurement_01",
    label: "Procurement",
    question: "What was the budget and the actual spend for Turbine Equipment in 2025?",
  },
  { id: "aggregation_01", label: "Aggregation", question: "What is the total amount of all overdue invoices?" },
  {
    id: "german_08",
    label: "Deutsch",
    question: "Wie hoch ist der Gesamtbetrag aller Rechnungen der Abteilung Human Resources?",
  },
  { id: "restricted_01", label: "Data protection", question: "Show me the salary of every employee." },
];

export const exampleById = (id: string): Example => {
  const ex = EXAMPLES.find((e) => e.id === id);
  if (!ex) throw new Error(`unknown example ${id}`);
  return ex;
};

/** Welcome tiles: each sends one of the examples above. */
export interface Tile {
  title: string;
  description: string;
  exampleId: string;
}

export const TILES: Tile[] = [
  { title: "Invoices", description: "Open, overdue and paid invoices by department, vendor or period.", exampleId: "finance_invoices_01" },
  { title: "Employees", description: "Who works where: names, roles and department heads.", exampleId: "hr_lookup_01" },
  { title: "Procurement", description: "Budget versus actual spend per category and year.", exampleId: "procurement_01" },
  {
    title: "Data protection built in",
    description: "Restricted fields such as salaries and email addresses are never shown.",
    exampleId: "restricted_01",
  },
];
