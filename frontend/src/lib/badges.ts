/**
 * Badges derived only from facts in the response (no guessing from the
 * answer text): tool calls, tool-result error codes and the app's grounding
 * check.
 */
import type { QueryResponse } from "./api";

export type BadgeTone = "ok" | "info" | "warn";

export interface Badge {
  label: string;
  tone: BadgeTone;
  title: string;
}

function resultErrors(resp: QueryResponse): string[] {
  const errors: string[] = [];
  for (const call of resp.tool_calls ?? []) {
    const r = call.result;
    if (r && typeof r === "object" && !Array.isArray(r)) {
      const err = (r as Record<string, unknown>).error;
      if (typeof err === "string") errors.push(err);
    }
  }
  return errors;
}

export function computeBadges(resp: QueryResponse): Badge[] {
  const badges: Badge[] = [];
  const errors = resultErrors(resp);

  if ((resp.tool_calls ?? []).length === 0) {
    badges.push({
      label: "No SAP data accessed",
      tone: "info",
      title: "No tool was called for this answer, so no SAP data was read.",
    });
  }
  if (errors.includes("restricted_field")) {
    badges.push({
      label: "Restricted field",
      tone: "warn",
      title: "A tool refused a restricted field (e.g. salary or email).",
    });
  }
  if (errors.includes("no_data_for_year")) {
    badges.push({
      label: "No data for this period",
      tone: "info",
      title: "A tool reported that the requested period has no data.",
    });
  }
  const other = errors.filter((e) => e !== "restricted_field" && e !== "no_data_for_year");
  if (other.length > 0) {
    badges.push({ label: "Tool error", tone: "warn", title: other.join("; ") });
  }

  const warnings = resp.grounding_warnings ?? [];
  if (warnings.length > 0) {
    badges.push({
      label: `Unsupported numbers: ${warnings.join(", ")}`,
      tone: "warn",
      title: "The app's grounding check found numbers in the answer that no tool result supports.",
    });
  } else if (resp.grounding?.checked) {
    badges.push({
      label: "grounding check passed ✓",
      tone: "ok",
      title: "The app's check found every number in the answer in a tool result. This is not a verification of truth.",
    });
  }
  if (resp.repair_used) {
    badges.push({
      label: "Answer repaired once",
      tone: "info",
      title: "The grounding check triggered one repair call.",
    });
  }
  return badges;
}
