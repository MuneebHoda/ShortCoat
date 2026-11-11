import { Document, pdf } from "@react-pdf/renderer";
import { ReportPDF } from "./ReportPDF";
import type { ReportDocument } from "./model";
import { ensurePDFGlyphs } from "./fonts";

/** No URLs or report strings are handed to network APIs. The result is memory-only. */
export async function renderReportPDF(document: ReportDocument): Promise<Blob> {
  await ensurePDFGlyphs(document);
  const instance = pdf(<ReportPDF document={document} />);
  try {
    return await instance.toBlob();
  } finally {
    // Release the renderer's copy, including on rendering failure.
    instance.updateContainer(<Document />);
  }
}
