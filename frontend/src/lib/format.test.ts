import { describe, expect, it } from "vitest";

import { formatCost, formatDuration, formatRelative, formatTokens } from "./format";

describe("formatters", () => {
  it("formats cost, tokens and durations", () => {
    expect(formatCost(0)).toBe("$0.00");
    expect(formatCost(0.0042)).toBe("$0.0042");
    expect(formatCost(1.5)).toBe("$1.50");
    expect(formatTokens(950)).toBe("950");
    expect(formatTokens(12_500)).toBe("12.5k");
    expect(formatTokens(2_000_000)).toBe("2.0M");
    expect(formatDuration(500)).toBe("500 ms");
    expect(formatDuration(13_500)).toBe("13.5 s");
    expect(formatDuration(125_000)).toBe("2m 5s");
  });

  it("formats relative times", () => {
    const now = new Date("2026-01-01T12:00:00Z");
    expect(formatRelative("2026-01-01T11:59:30Z", now)).toBe("just now");
    expect(formatRelative("2026-01-01T11:30:00Z", now)).toBe("30 min ago");
    expect(formatRelative("2026-01-01T09:00:00Z", now)).toBe("3 h ago");
  });
});
