import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import {
  NOTICE_MARKDOWN,
  NOTICE_VERSION,
  noticeBlocks,
  noticeMarkdown,
} from "./privacy-notice";

// Vitest runs from client/; the approved notice lives in the repository docs.
const doc = readFileSync(
  resolve(process.cwd(), "../docs/PRIVACY_NOTICE.md"),
  "utf8",
);

function approvedText(markdown: string) {
  const start = markdown.indexOf("<!-- notice:start -->\n");
  const end = markdown.indexOf("<!-- notice:end -->");
  expect(start).toBeGreaterThan(-1);
  expect(end).toBeGreaterThan(start);
  return markdown.slice(start + "<!-- notice:start -->\n".length, end);
}

describe("privacy notice version 1", () => {
  it("is the approved text in docs/PRIVACY_NOTICE.md, word for word", () => {
    expect(NOTICE_VERSION).toBe(1);
    expect(doc).toContain("# Privacy notice (version 1)");
    expect(NOTICE_MARKDOWN).toBe(approvedText(doc));
  });

  it("detects any changed word (negative control)", () => {
    const changed = NOTICE_MARKDOWN.replace("30 days", "31 days");
    expect(changed).not.toBe(approvedText(doc));
  });

  it("splits into display blocks without dropping or rewording anything", () => {
    const blocks = noticeBlocks();
    expect(noticeMarkdown(blocks)).toBe(NOTICE_MARKDOWN);
    expect(blocks[0]).toEqual({
      kind: "title",
      text: "Before you start: how ShortCoat handles your information",
    });
    expect(blocks.filter((block) => block.kind === "heading")).toHaveLength(3);
    expect(blocks.filter((block) => block.kind === "list")).toHaveLength(3);
    expect(blocks.at(-1)).toEqual({
      kind: "acknowledgement",
      text: "I understand how ShortCoat handles my information.",
    });
  });
});
