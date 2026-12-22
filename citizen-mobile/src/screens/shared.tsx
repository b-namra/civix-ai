import { StyleSheet, Text, View } from "react-native";
import { translate, type Locale, type TranslationKey } from "../i18n";
import { palette } from "../components/ui";
import { roadStatusKey, wasNotCounted, type RoadStatus } from "../report/status";

export const t = (locale: Locale) => (key: TranslationKey, vars?: Record<string, string | number>) =>
  translate(locale, key, vars);

/** The six things a person can report (the backend's report categories), in this order. */
export const reportCategories: [string, TranslationKey][] = [
  ["ROAD_DAMAGE", "catRoadDamage"],
  ["GARBAGE", "catGarbage"],
  ["ILLEGAL_DUMPING", "catDumping"],
  ["WATERLOGGING", "catWaterlogging"],
  ["ROAD_OBSTRUCTION", "catObstruction"],
  ["OTHER", "catOther"],
];

/** Labels for every category a report can come back with, including the older names. */
export const categoryKeys: [string, TranslationKey][] = [
  ...reportCategories,
  ["POTHOLE", "catPothole"],
  ["FLOOD", "catFlood"],
  ["FALLEN_TREE", "catTree"],
];

export function categoryLabel(locale: Locale, category: string | null): string {
  const found = categoryKeys.find(([code]) => code === category);
  return found ? translate(locale, found[1]) : (category ?? "").replaceAll("_", " ");
}

/** The road status a report produced, in plain words, and whether the report counted. */
export function RoadStatusLine({ locale, status }: { locale: Locale; status: RoadStatus }) {
  const say = t(locale);
  const tone =
    status.status === "CLOSED" || status.status === "LIKELY_BLOCKED"
      ? palette.red
      : status.status === "CAUTION"
        ? palette.orange
        : palette.muted;
  return (
    <View style={[styles.roadBox, { borderColor: tone }]} accessibilityRole="summary">
      <Text style={styles.roadTitle}>{say("roadStatusTitle")}</Text>
      <Text style={[styles.roadText, { color: tone }]}>{say(roadStatusKey(status.status))}</Text>
      <Text style={styles.roadNote}>
        {wasNotCounted(status) ? say("roadNotCounted") : say("roadCounted")}
      </Text>
    </View>
  );
}

/** The prompt shown to anyone who is not signed in. */
export function SignInPrompt({
  locale,
  onPress,
  compact,
}: {
  locale: Locale;
  onPress: () => void;
  compact?: boolean;
}) {
  const say = t(locale);
  return (
    <View style={styles.prompt} accessibilityRole="alert">
      <Text style={styles.promptText}>{say("signInPrompt")}</Text>
      {!compact && <Text style={styles.promptSub}>{say("accountIntro")}</Text>}
      <Text style={styles.promptLink} onPress={onPress} accessibilityRole="button">
        {say("signIn")} ›
      </Text>
    </View>
  );
}

export const shared = StyleSheet.create({
  page: { flex: 1, backgroundColor: "#f7f9f8" },
  content: { padding: 18, paddingBottom: 40, gap: 12 },
  intro: { color: palette.muted, fontSize: 14, lineHeight: 20 },
  label: { color: palette.ink, fontWeight: "800", fontSize: 13, marginTop: 6 },
  input: {
    borderWidth: 1,
    borderColor: palette.line,
    borderRadius: 12,
    backgroundColor: "#fff",
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 15,
    color: palette.ink,
  },
  card: {
    backgroundColor: "#fff",
    borderRadius: 16,
    borderWidth: 1,
    borderColor: palette.line,
    padding: 14,
    gap: 8,
  },
  row: { flexDirection: "row", gap: 10 },
  flex: { flex: 1 },
  title: { color: palette.ink, fontWeight: "800", fontSize: 15 },
  meta: { color: palette.muted, fontSize: 12, lineHeight: 17 },
  error: { color: palette.red, fontSize: 13, fontWeight: "700" },
  ok: { color: palette.green, fontSize: 13, fontWeight: "700" },
});

const styles = StyleSheet.create({
  prompt: {
    backgroundColor: "#fff7e6",
    borderColor: palette.amber,
    borderWidth: 1,
    borderRadius: 14,
    padding: 12,
    gap: 4,
  },
  promptText: { color: palette.ink, fontWeight: "800", fontSize: 14 },
  promptSub: { color: palette.muted, fontSize: 12, lineHeight: 17 },
  promptLink: { color: palette.teal, fontWeight: "800", fontSize: 14, marginTop: 4 },
  roadBox: { borderWidth: 1, borderRadius: 12, padding: 10, gap: 3, backgroundColor: "#fff" },
  roadTitle: { color: palette.muted, fontSize: 11, fontWeight: "800" },
  roadText: { fontSize: 14, fontWeight: "800" },
  roadNote: { color: palette.muted, fontSize: 12 },
});
