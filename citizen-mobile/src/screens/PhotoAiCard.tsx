import { StyleSheet, Text, View } from "react-native";
import { palette } from "../components/ui";
import type { Locale } from "../i18n";
import type { PhotoAi } from "../report/status";
import { categoryLabel, shared, t } from "./shared";

const pretty = (label: string) => label.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());

/** What the automatic photo check said about a report's photo, labelled as automatic. */
export function PhotoAiCard({ locale, ai }: { locale: Locale; ai: PhotoAi }) {
  const say = t(locale);
  const top = ai.detections[0];
  return (
    <View style={styles.box} accessibilityLabel={say("aiTitle")}>
      <Text style={styles.title}>{say("aiTitle")}</Text>
      {ai.status === "pending" && <Text style={shared.meta}>{say("aiPending")}</Text>}
      {ai.status === "not_assessed" && <Text style={shared.meta}>{say("aiNotAssessed")}</Text>}
      {ai.status === "failed" && <Text style={shared.meta}>{say("aiFailed")}</Text>}
      {ai.status === "assessed" && !top && <Text style={shared.meta}>{say("aiNone")}</Text>}
      {ai.status === "assessed" &&
        ai.detections.slice(0, 3).map((d, index) => (
          <Text key={`${d.label}-${index}`} style={styles.found}>
            {say("aiFound", { what: d.category ? categoryLabel(locale, d.category) : pretty(d.label) })} ·{" "}
            {say("aiConfidence", { p: Math.round(d.confidence * 100) })}
          </Text>
        ))}
      <Text style={shared.meta}>{say("aiNote")}</Text>
    </View>
  );
}
/** True while the photo check has not finished. */
export const aiPending = (ai: PhotoAi | null | undefined) => ai?.status === "pending";

const styles = StyleSheet.create({
  box: { borderWidth: 1, borderColor: "#c8d3f0", backgroundColor: "#f3f6ff", borderRadius: 12, padding: 10, gap: 4 },
  title: { color: palette.indigo, fontSize: 12, fontWeight: "800" },
  found: { color: palette.ink, fontSize: 14, fontWeight: "700" },
});
