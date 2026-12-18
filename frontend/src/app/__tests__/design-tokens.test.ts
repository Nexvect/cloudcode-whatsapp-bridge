// @vitest-environment node
/**
 * Guard for the design tokens: pages must use the semantic colour utilities from globals.css
 * (text-fg-muted, bg-danger-subtle, border-line, …), never Tailwind's raw palette
 * (text-gray-600, bg-red-50, …). Raw palette colours do not switch with dark mode.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const SRC = fileURLToPath(new URL("../..", import.meta.url));
const RAW_PALETTE =
  /(?<![\w-])(?:[a-z-]+:)*(?:bg|text|border|divide|ring|outline|fill|stroke|from|via|to|placeholder|decoration|accent|caret|shadow)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d{2,3}(?![\w-])/g;

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "__tests__" ? [] : sourceFiles(path);
    return /\.(tsx?|css)$/.test(name) ? [path] : [];
  });
}

describe("design tokens", () => {
  it("no component uses Tailwind's raw colour palette", () => {
    const offenders = sourceFiles(SRC).flatMap((file) =>
      [...readFileSync(file, "utf8").matchAll(RAW_PALETTE)].map(
        (match) => `${relative(SRC, file)}: ${match[0]}`,
      ),
    );
    expect(offenders).toEqual([]);
  });
});
