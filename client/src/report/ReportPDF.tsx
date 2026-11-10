import { Document, Page, StyleSheet, Text, View } from "@react-pdf/renderer";
import type { ReportDocument } from "./model";
import "./fonts";
const styles = StyleSheet.create({
  page: {
    padding: 44,
    paddingBottom: 58,
    fontFamily: ["Report Sans", "Report Emoji"],
    fontSize: 10,
    lineHeight: 1.55,
    color: "#1b2940",
  },
  title: { fontSize: 24, lineHeight: 1.3, color: "#1647b8", marginBottom: 12 },
  heading: {
    fontSize: 14,
    lineHeight: 1.4,
    color: "#1647b8",
    marginTop: 18,
    marginBottom: 6,
  },
  text: { marginBottom: 6 },
  quote: {
    marginLeft: 12,
    paddingLeft: 9,
    borderLeftWidth: 2,
    borderLeftColor: "#7c9de5",
    marginBottom: 8,
  },
  footer: {
    position: "absolute",
    bottom: 24,
    left: 44,
    right: 44,
    fontSize: 8,
    lineHeight: 1.2,
    height: 14,
    color: "#526078",
  },
});

export function ReportPDF({ document }: { document: ReportDocument }) {
  return (
    <Document title="Practice report" author="ShortCoat" language="en">
      <Page size="A4" style={styles.page}>
        <Text style={styles.title}>{document.title}</Text>
        <Text style={styles.text}>{document.status}</Text>
        {document.sections.map((section, index) => (
          <View key={index}>
            <Text style={styles.heading} minPresenceAhead={34}>
              {section.title}
            </Text>
            {section.paragraphs.map((text, i) => (
              <Text style={styles.text} key={i}>
                {text}
              </Text>
            ))}
            {section.bullets?.map((text, i) => (
              <Text style={styles.text} key={i}>
                • {text}
              </Text>
            ))}
            {section.quotes?.map((quote, i) => (
              <Text style={styles.quote} key={i}>
                “{quote.text}” ({quote.segmentId})
              </Text>
            ))}
            {section.sampleAnswer && (
              <>
                <Text style={styles.heading}>Full sample answer</Text>
                <Text>{section.sampleAnswer}</Text>
              </>
            )}
          </View>
        ))}
        <Text
          fixed
          style={styles.footer}
          render={({ pageNumber, totalPages }) =>
            `AI-generated practice feedback • ${pageNumber} / ${totalPages}`
          }
        />
      </Page>
      <Page size="A4" style={styles.page}>
        <Text style={styles.title}>Full transcript appendix</Text>
        {!document.transcript.length && (
          <Text>No transcript is available.</Text>
        )}
        {document.transcript.map((turn) => (
          <View key={turn.id}>
            <Text style={styles.heading} minPresenceAhead={30}>
              {turn.speaker === "student" ? "You" : "Interviewer"}
              {turn.typed ? " (typed)" : ""} · {turn.id}
            </Text>
            <Text style={styles.text}>{turn.text}</Text>
          </View>
        ))}
        <Text
          fixed
          style={styles.footer}
          render={({ pageNumber, totalPages }) =>
            `Full transcript • ${pageNumber} / ${totalPages}`
          }
        />
      </Page>
    </Document>
  );
}
