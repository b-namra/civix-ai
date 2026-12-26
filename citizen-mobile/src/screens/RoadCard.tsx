import { useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { getStretchAssessment, type StretchAssessment } from "../routing/api";
import { STATUS_COLOUR } from "../routing/model";
import { shared, t } from "./shared";

const WORDS: Record<string, TranslationKey> = {
  CLOSED: "legendClosed",
  RESTRICTED: "legendCaution",
  LIKELY_BLOCKED: "legendBlocked",
  CAUTION: "legendCaution",
  FLOOD_PRONE: "legendFlood",
  OPEN: "statusOpen",
  UNKNOWN: "statusUnknown",
};
export const colourOf = (status: string): string =>
  status === "FLOOD_PRONE" ? "#1c7ed6" : status === "RESTRICTED" ? STATUS_COLOUR.CAUTION : ((STATUS_COLOUR as Record<string, string>)[status] ?? STATUS_COLOUR.UNKNOWN);

/** A tapped road: its name, its status and, when the server can say, how sure it is and why. */
export function RoadCard({
  locale,
  name,
  stretchId,
  status,
  onClose,
}: {
  locale: Locale;
  name: string | null;
  stretchId: string | null;
  /** Known from the overview layer; otherwise the card asks the server. */
  status?: string;
  onClose: () => void;
}) {
  const say = t(locale);
  const [loaded, setLoaded] = useState<{ id: string; value?: StretchAssessment; failed?: boolean }>();
  useEffect(() => {
    if (!stretchId) return;
    let live = true;
    getStretchAssessment(stretchId)
      .then((value) => live && setLoaded({ id: stretchId, value }))
      .catch(() => live && setLoaded({ id: stretchId, failed: true }));
    return () => {
      live = false;
    };
  }, [stretchId]);

  const mine = loaded?.id === stretchId ? loaded : undefined;
  const assessment = mine?.value;
  const shown = assessment?.status ?? status;
  const percent = assessment ? Math.round(assessment.confidence * 100) : null;
  return (
    <View style={[shared.card, styles.card]} accessibilityLabel="Road details">
      <View style={shared.row}>
        <View style={shared.flex}>
          <Text style={shared.title}>{name?.trim() || say("roadUnnamed")}</Text>
          {shown && (
            <Text style={[styles.pill, { backgroundColor: colourOf(shown) }]}>{say(WORDS[shown] ?? "statusUnknown")}</Text>
          )}
          {!shown && stretchId && !mine?.failed && <Text style={shared.meta}>{say("roadChecking")}</Text>}
        </View>
        <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel={say("close")} hitSlop={10}>
          <Text style={styles.close}>✕</Text>
        </Pressable>
      </View>
      {mine?.failed && <Text style={shared.meta}>{say("roadUnavailable")}</Text>}
      {percent !== null && (
        <View>
          <Text style={shared.meta}>
            {say("roadConfidence")}: {percent}%
          </Text>
          <View style={styles.bar}>
            <View style={[styles.barFill, { width: `${percent}%` }]} />
          </View>
        </View>
      )}
      {assessment && (
        <View>
          <Text style={shared.label}>{say("roadWhy")}</Text>
          {assessment.reasons.length === 0 ? (
            <Text style={shared.meta}>{say("roadNoInfo")}</Text>
          ) : (
            assessment.reasons.map((reason) => (
              <Text key={reason.code + reason.text} style={shared.meta}>
                • {reason.text}
              </Text>
            ))
          )}
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  card: { borderColor: "#c9d8d8" },
  pill: {
    alignSelf: "flex-start",
    marginTop: 4,
    paddingHorizontal: 10,
    paddingVertical: 3,
    borderRadius: 999,
    overflow: "hidden",
    color: "#fff",
    fontSize: 12,
    fontWeight: "800",
  },
  close: { color: palette.muted, fontSize: 18, fontWeight: "700" },
  bar: { height: 6, borderRadius: 3, backgroundColor: "#e3eaea", marginTop: 4 },
  barFill: { height: 6, borderRadius: 3, backgroundColor: palette.teal },
});
