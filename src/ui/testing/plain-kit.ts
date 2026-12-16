/**
 * An AppKit stand-in for page tests: the kit's barrel pulls in the chart engine, which the test runtime cannot load,
 * so every part it exports renders as a plain `div` around its children (a chart, with none, as an empty one). Use
 * as `vi.mock("@databricks/appkit-ui/react", async () => (await import("@/testing/plain-kit")).plainKit())`.
 */

import { createElement, type ReactNode } from "react";

export function plainKit(): Record<string, unknown> {
  const part = ({ children }: { children?: ReactNode }) => createElement("div", null, children);
  // "then" stays undefined, so the module is not taken for a promise when it is awaited; `has` answers for every
  // other name, as vitest asks whether the mock defines an export before it reads it
  return new Proxy({}, { get: (_, key) => (key === "then" ? undefined : part), has: (_, key) => key !== "then" });
}
