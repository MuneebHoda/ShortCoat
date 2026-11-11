import { Font } from "@react-pdf/renderer";
// Decode bundled fonts inside the worker; the production server does not serve TTF.
import fontSource from "./assets/NotoSans-Regular.ttf?inline";
import emojiSource from "./assets/NotoEmoji-Regular.ttf?inline";
import type { ReportDocument } from "./model";

const descriptor = {
  fontFamily: "Report Sans",
  fontStyle: "normal" as const,
  fontWeight: 400,
};
Font.register({ family: descriptor.fontFamily, src: fontSource });
Font.register({ family: "Report Emoji", src: emojiSource });
Font.registerHyphenationCallback((word) => [...word]);

/** Fail visibly rather than silently losing unsupported transcript characters. */
export async function ensurePDFGlyphs(document: ReportDocument): Promise<void> {
  await Font.load(descriptor);
  await Font.load({ ...descriptor, fontFamily: "Report Emoji" });
  const font = Font.getFont(descriptor).data;
  const emoji = Font.getFont({
    ...descriptor,
    fontFamily: "Report Emoji",
  }).data;
  const texts = [
    document.title,
    document.status,
    ...document.sections.flatMap((section) => [
      section.title,
      ...section.paragraphs,
      ...(section.bullets ?? []),
      ...(section.quotes ?? []).map((quote) => quote.text),
      section.sampleAnswer ?? "",
    ]),
    ...document.transcript.map((turn) => turn.text),
  ];
  for (const text of texts)
    for (const character of text) {
      if (
        !/\s/u.test(character) &&
        !font?.hasGlyphForCodePoint(character.codePointAt(0)!) &&
        !emoji?.hasGlyphForCodePoint(character.codePointAt(0)!)
      )
        throw new Error("PDF font coverage is unavailable.");
    }
}
