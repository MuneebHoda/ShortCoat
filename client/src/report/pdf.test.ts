// @vitest-environment node
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { Font } from "@react-pdf/renderer";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";
import { describe, expect, it } from "vitest";
import { syntheticReport } from "../../tests/fixtures/report";
import { buildReportDocument, defaultReportOptions } from "./model";
import { renderReportPDF } from "./pdf";

Font.getRegisteredFonts()["Report Sans"].sources[0].src = join(
  dirname(fileURLToPath(import.meta.url)),
  "assets/NotoSans-Regular.ttf",
);
Font.getRegisteredFonts()["Report Emoji"].sources[0].src = join(
  dirname(fileURLToPath(import.meta.url)),
  "assets/NotoEmoji-Regular.ttf",
);

describe("real PDF serialization", () => {
  it("rejects unsupported glyphs instead of silently corrupting the transcript", async () => {
    const base = syntheticReport();
    const model = buildReportDocument(
      syntheticReport({
        transcript: [
          ...base.transcript,
          {
            id: "extra",
            speaker: "student",
            itemId: null,
            typed: true,
            text: "SYNTHETIC_PRIVATE_漢字",
          },
        ],
      }),
      defaultReportOptions,
    );
    await expect(renderReportPDF(model)).rejects.toThrow(
      "PDF font coverage is unavailable.",
    );
  });
  it("parses a long paginated full transcript with Unicode, literal markup, sparse feedback and display flags", async () => {
    const marker =
      "SYNTHETIC café naïve λ “quote” <script>alert(1)</script> & 50%";
    const base = syntheticReport();
    const transcript = [
      ...base.transcript,
      ...Array.from({ length: 18 }, (_, i) => ({
        id: `long_${i}`,
        speaker: "student" as const,
        itemId: null,
        typed: i % 2 === 0,
        text: `${marker} ${"Practice reflection. ".repeat(70)} END_${i}`,
      })),
    ];
    const model = buildReportDocument(
      syntheticReport({ transcript }),
      defaultReportOptions,
    );
    const blob = await renderReportPDF(model);
    expect(blob.type).toBe("application/pdf");
    const data = new Uint8Array(await blob.arrayBuffer());
    expect(new TextDecoder().decode(data.slice(0, 5))).toBe("%PDF-");
    const loading = getDocument({
      data,
      useSystemFonts: false,
    });
    const document = await loading.promise;
    try {
      expect(document.numPages).toBeGreaterThan(4);
      let text = "";
      for (let n = 1; n <= document.numPages; n++) {
        const page = await document.getPage(n);
        const content = await page.getTextContent();
        text += content.items
          .map((item) => ("str" in item ? item.str : ""))
          .join(" ");
        expect(await page.getAnnotations()).toEqual([]);
      }
      expect(text).toContain("Full transcript appendix");
      expect(text).toContain("café naïve λ");
      expect(text).toContain("😀");
      expect(text).toContain("<script>alert(1)</script>");
      for (let i = 0; i < 18; i++) expect(text).toContain(`END_${i}`);
      expect(text).not.toContain("Synthetic label");
      expect(text).not.toContain("Weighted average");
      expect(text).toContain("Question score: 3.5 / 5");
      expect(await document.getJSActions()).toBeNull();
      expect(await document.getAttachments()).toBeNull();
    } finally {
      await loading.destroy();
    }
  }, 30000);
  it("exports a transcript-only insufficient-evidence result without invented assessment", async () => {
    const model = buildReportDocument(
      syntheticReport({
        status: "insufficient_evidence",
        report: null,
        items: [],
        delivery: null,
      }),
      defaultReportOptions,
    );
    const blob = await renderReportPDF(model);
    expect(blob.size).toBeGreaterThan(1000);
    expect(model.status).toContain("Insufficient evidence");
  });
});
