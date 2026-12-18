import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import App, { NAME_DISCLAIMER } from "./App";
import { answered, tableAnswer } from "./test/fixtures";

const SHA = "f594f86ba607dd4481f7e3eb07a58975d0c843af8f2af865080db186eaa7ab05";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("asks an example question and shows the answer, model and dataset", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url === "/api/health") return jsonResponse({ status: "ok" });
      if (url === "/api/dataset") return jsonResponse({ dataset: "data-v2", sha256: SHA, app_dir: "C:\\secret" });
      if (url === "/api/query") return jsonResponse(answered);
      return jsonResponse({ detail: "not found" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<App />);
    await screen.findByText("Backend online");
    await screen.findByText("data-v2 · f594f86ba607…");
    expect(document.body.textContent).not.toContain("secret");

    fireEvent.click(screen.getByRole("button", { name: /Aggregation:/ }));
    await screen.findByText("10,259,015.53 EUR");
    expect(screen.getAllByText("mistral-small-latest").length).toBeGreaterThan(0);
    const queryCall = fetchMock.mock.calls.find(([u]) => u === "/api/query") as unknown as [string, RequestInit];
    expect(JSON.parse(String(queryCall[1].body))).toEqual({ question: "What is the total amount of all overdue invoices?" });
  });

  it("lays out a sidebar with status and grouped examples next to the chat", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ status: "ok" })));
    render(<App />);
    await screen.findByText("Backend online");
    const aside = screen.getByRole("complementary", { name: "Status and examples" });
    expect(within(aside).getByRole("heading", { level: 1, name: "Voltara Finance Assistant" })).toBeTruthy();
    expect(within(aside).getByRole("region", { name: "System status" })).toBeTruthy();
    const groups = within(aside)
      .getAllByRole("heading", { level: 3 })
      .map((h) => h.textContent);
    expect(groups).toEqual(["HR", "Invoices", "Procurement", "Aggregation", "Deutsch", "Data protection"]);
    const main = screen.getByRole("main");
    expect(within(main).getByRole("heading", { name: "Ask your SAP finance data in plain language" })).toBeTruthy();
    expect(screen.getByLabelText("Your question")).toBeTruthy();
  });

  it("sends a welcome tile's question and hides the welcome state", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url === "/api/health") return jsonResponse({ status: "ok" });
      if (url === "/api/dataset") return jsonResponse({ dataset: "data-v2", sha256: SHA });
      if (url === "/api/query") return jsonResponse(tableAnswer);
      return jsonResponse({ detail: "not found" }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<App />);
    await screen.findByText("Backend online");
    fireEvent.click(within(screen.getByRole("main")).getByRole("button", { name: /^Invoices/ }));
    await screen.findByText("109,824.51");
    expect(screen.queryByText("Ask your SAP finance data in plain language")).toBeNull();
    const queryCall = fetchMock.mock.calls.find(([u]) => u === "/api/query") as unknown as [string, RequestInit];
    expect(JSON.parse(String(queryCall[1].body))).toEqual({ question: "Which invoices of Finance & Controlling are overdue?" });
    expect(document.querySelector("tr.total-row")).toBeTruthy();
  });

  it("explains the fictitious company name in a tooltip", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse({ status: "ok" })));
    render(<App />);
    const label = screen.getByText("(fictitious company)");
    expect(label.getAttribute("title")).toBe(NAME_DISCLAIMER);
    expect(NAME_DISCLAIMER).toContain("any resemblance to real companies");
    await screen.findByText("Backend online");
  });

  it("shows the offline state and disables sending when the backend is down", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    render(<App />);
    await screen.findByText("Backend offline");
    expect(screen.getByText(/backend is offline/i)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    await waitFor(() =>
      expect((screen.getByRole("button", { name: /^HR:/ }) as HTMLButtonElement).disabled).toBe(true),
    );
  });

  it("shows an error message when a query fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/health") return jsonResponse({ status: "ok" });
        if (url === "/api/dataset") return jsonResponse({ dataset: "data-v2", sha256: SHA });
        return jsonResponse({ detail: "The language model provider timed out." }, 504);
      }),
    );
    render(<App />);
    await screen.findByText("Backend online");
    fireEvent.change(screen.getByLabelText("Your question"), { target: { value: "Who is the head of IT?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("The language model provider timed out.");
  });
});
