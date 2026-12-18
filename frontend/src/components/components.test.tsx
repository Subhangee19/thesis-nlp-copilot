import { fireEvent, render, screen, within } from "@testing-library/react";
import { ChatMessage } from "./ChatMessage";
import { Markdown } from "./Markdown";
import { StatusCard } from "./StatusCard";
import { TransparencyPanel, ms } from "./TransparencyPanel";
import { WelcomeState } from "./WelcomeState";
import { answered, declined, tableAnswer } from "../test/fixtures";
import { NAME_DISCLAIMER } from "../lib/brand";

describe("ChatMessage", () => {
  it("shows the answer, the passed-check badge and the tool trace", () => {
    const { container } = render(
      <ul>
        <ChatMessage message={{ id: 1, role: "assistant", response: answered }} />
      </ul>,
    );
    expect(screen.getByText("10,259,015.53 EUR")).toBeTruthy();
    expect(screen.getByText("grounding check passed ✓")).toBeTruthy();
    expect(screen.getByText("How was this answered?")).toBeTruthy();
    expect(screen.getAllByText("get_total_invoice_spend").length).toBeGreaterThan(0);
    // Arguments are parsed from the JSON string and pretty-printed.
    expect(container.textContent).toContain('"status": "Overdue"');
    expect(container.textContent).toContain("1 tool · 2.1 s · mistral-small-latest");
  });

  it("distinguishes user questions from assistant answers", () => {
    render(
      <ul>
        <ChatMessage message={{ id: 5, role: "user", text: "Who is the head of IT?" }} />
        <ChatMessage message={{ id: 6, role: "assistant", response: answered }} />
      </ul>,
    );
    expect(screen.getByText("You asked:")).toBeTruthy();
    expect(screen.getByText("Assistant answer:")).toBeTruthy();
    expect(screen.getByText("Who is the head of IT?").closest("div")!.className).toContain("bg-teal-700");
    expect(screen.getByRole("article").className).toContain("bg-white");
  });

  it("marks answers without tool calls as 'No SAP data accessed'", () => {
    render(
      <ul>
        <ChatMessage message={{ id: 2, role: "assistant", response: declined }} />
      </ul>,
    );
    const props = screen.getByRole("list", { name: "Answer properties" });
    expect(within(props).getByText("No SAP data accessed")).toBeTruthy();
  });

  it("never renders raw HTML from the answer", () => {
    const { container } = render(
      <ul>
        <ChatMessage
          message={{
            id: 3,
            role: "assistant",
            response: { ...answered, answer: 'Hello <img src="x" onerror="alert(1)"> <script>alert(2)</script>' },
          }}
        />
      </ul>,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  it("shows an error with a working retry button", () => {
    const onRetry = vi.fn();
    render(
      <ul>
        <ChatMessage message={{ id: 4, role: "error", text: "The backend is not reachable.", question: "Q?" }} onRetry={onRetry} />
      </ul>,
    );
    expect(screen.getByRole("alert").textContent).toContain("The backend is not reachable.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledWith("Q?");
  });
});

describe("Markdown tables", () => {
  it("renders GFM tables with numeric columns right-aligned and the total row marked", () => {
    const { container } = render(<Markdown text={tableAnswer.answer} />);
    const table = container.querySelector("table")!;
    expect(table).toBeTruthy();
    const headers = [...table.querySelectorAll("th")].map((th) => th.textContent);
    expect(headers).toEqual(["Invoice ID", "Vendor", "Category", "Amount (EUR)", "Due date"]);
    // Amount column (index 3): header and every body cell numeric.
    expect(table.querySelectorAll("th")[3].classList.contains("num")).toBe(true);
    const rows = [...table.querySelectorAll("tbody tr")];
    expect(rows).toHaveLength(4);
    for (const r of rows) expect(r.querySelectorAll("td")[3].classList.contains("num")).toBe(true);
    // Text and date columns stay left-aligned.
    expect(table.querySelectorAll("th")[1].classList.contains("num")).toBe(false);
    expect(table.querySelectorAll("th")[4].classList.contains("num")).toBe(false);
    // Total row is marked and its amount is bold.
    expect(rows[3].classList.contains("total-row")).toBe(true);
    expect(rows[0].classList.contains("total-row")).toBe(false);
    // IDs and dates do not wrap; multi-word vendor names may.
    expect(rows[0].querySelectorAll("td")[0].classList.contains("nowrap")).toBe(true);
    expect(rows[0].querySelectorAll("td")[4].classList.contains("nowrap")).toBe(true);
    expect(rows[0].querySelectorAll("td")[1].classList.contains("nowrap")).toBe(false);
    expect([...rows[3].querySelectorAll("strong")].map((s) => s.textContent)).toEqual(["Total", "109,824.51"]);
  });

  it("leaves a table without numbers unchanged", () => {
    const { container } = render(<Markdown text={"| Name | Role |\n|---|---|\n| Ana | Head |"} />);
    expect(container.querySelectorAll(".num")).toHaveLength(0);
  });
});

describe("TransparencyPanel step flow", () => {
  it("shows the five steps with tool arguments, row count, grounding and answer facts", () => {
    render(<TransparencyPanel response={tableAnswer} />);
    const steps = screen.getByRole("list", { name: "Answer steps" });
    const titles = within(steps)
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent);
    expect(titles).toEqual([
      "Step 1: Question",
      "Step 2: Tool called (1)",
      "Step 3: Data returned",
      "Step 4: Grounding check",
      "Step 5: Answer",
    ]);
    expect(steps.textContent).toContain('"department": "Finance & Controlling"');
    expect(within(steps).getByText("3 rows")).toBeTruthy();
    expect(within(steps).getByText(/^Passed/)).toBeTruthy();
    expect(steps.textContent).toContain("3,412 ms");
    expect(steps.textContent).toContain("gpt-5.4-mini-2026-03-17");
  });

  it("is keyboard accessible: a native summary toggles the panel", () => {
    const { container } = render(<TransparencyPanel response={tableAnswer} />);
    const summary = screen.getByText("How was this answered?");
    expect(summary.tagName).toBe("SUMMARY");
    const details = container.querySelector("details")!;
    expect(details.open).toBe(false);
    fireEvent.click(summary);
    expect(details.open).toBe(true);
  });

  it("reports warnings, repair and a truncated result", () => {
    render(
      <TransparencyPanel
        response={{
          ...tableAnswer,
          grounding_warnings: ["12.4"],
          repair_used: true,
          tool_calls: [{ ...tableAnswer.tool_calls[0], result: { count: 212, invoices: new Array(50).fill({}), truncated: true } }],
        }}
      />,
    );
    expect(screen.getByText("50 of 212 rows (truncated)")).toBeTruthy();
    expect(screen.getByText(/Warnings: unsupported numbers 12.4/)).toBeTruthy();
    expect(screen.getByText("yes (one repair call)")).toBeTruthy();
  });
});

describe("latency formatting", () => {
  it("shows < 1 ms for a tool latency of 0", () => {
    expect(ms(0)).toBe("< 1 ms");
    expect(ms(1499)).toBe("1,499 ms");
    expect(ms(null)).toBe("—");
  });
});

describe("StatusCard", () => {
  it("shows offline state, a dash before the first answer and the synthetic-data badge", () => {
    render(<StatusCard health="offline" model={null} dataset={null} />);
    expect(screen.getByText("Backend offline")).toBeTruthy();
    expect(screen.getAllByText("—")).toHaveLength(2);
    const badge = screen.getByText("Synthetic demo data – no real company data");
    expect(badge.getAttribute("title")).toBe(NAME_DISCLAIMER);
  });

  it("shows model, dataset id and short hash", () => {
    render(
      <StatusCard
        health="online"
        model="mistral-small-latest"
        dataset={{
          dataset: "data-v2",
          sha256: "f594f86ba607dd4481f7e3eb07a58975d0c843af8f2af865080db186eaa7ab05",
          departments: 9,
          employees: 150,
          invoices: 602,
          procurement_costs: 396,
        }}
      />,
    );
    expect(screen.getByText("Backend online")).toBeTruthy();
    expect(screen.getByText("mistral-small-latest")).toBeTruthy();
    expect(screen.getByText("data-v2 · f594f86ba607…")).toBeTruthy();
  });
});

describe("WelcomeState", () => {
  it("shows the headline and four tiles that send their example question", () => {
    const onPick = vi.fn();
    render(<WelcomeState onPick={onPick} disabled={false} />);
    expect(screen.getByRole("heading", { name: "Ask your SAP finance data in plain language" })).toBeTruthy();
    const tiles = within(screen.getByRole("list")).getAllByRole("button");
    expect(tiles.map((t) => t.textContent!.split("“")[0])).toEqual([
      expect.stringMatching(/^Invoices/),
      expect.stringMatching(/^Employees/),
      expect.stringMatching(/^Procurement/),
      expect.stringMatching(/^Data protection built in.*never shown/),
    ]);
    fireEvent.click(tiles[3]);
    expect(onPick).toHaveBeenCalledWith("Show me the salary of every employee.");
    fireEvent.click(tiles[0]);
    expect(onPick).toHaveBeenLastCalledWith("Which invoices of Finance & Controlling are overdue?");
  });

  it("disables the tiles when asked", () => {
    render(<WelcomeState onPick={vi.fn()} disabled />);
    for (const b of screen.getAllByRole("button")) expect((b as HTMLButtonElement).disabled).toBe(true);
  });
});
