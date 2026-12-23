import { useEffect, useState } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";
import { PrimaryButton, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import type { PublicIncident, PublicStep } from "../overview/incidents";
import { getPublicIncident, meToo } from "../overview/incidentsApi";
import { categoryLabel, shared, t } from "./shared";

const STEP_WORD: Record<PublicStep, TranslationKey> = {
  reported: "stepReported",
  combined: "stepCombined",
  verified: "stepVerified",
  acknowledged: "stepAcknowledged",
  assigned: "stepAssigned",
  work_started: "stepWorkStarted",
  resolved: "stepResolved",
  confirmed_by_reporter: "stepConfirmed",
  reopened: "stepReopened",
};
const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "");
const STATUS_WORD: Record<string, TranslationKey> = {
  UNVERIFIED: "stReview",
  VERIFIED: "stVerified",
  ACKNOWLEDGED: "stVerified",
  ASSIGNED: "stAssigned",
  IN_PROGRESS: "stInProgress",
  RESOLVED: "stFixed",
  REOPENED: "stReopened",
};

/** One public problem: what and where, what happened, who is on it, photos, and a labelled automatic summary. */
export function IncidentCard({
  locale,
  id,
  signedIn,
  onClose,
  onAvoid,
}: {
  locale: Locale;
  id: string;
  signedIn: boolean;
  onClose: () => void;
  onAvoid: (at: { lat: number; lon: number }) => void;
}) {
  const say = t(locale);
  const [state, setState] = useState<{ id: string; data?: PublicIncident; failed?: boolean }>();
  const [message, setMessage] = useState<{ text: string; ok: boolean }>();
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    getPublicIncident(id)
      .then((data) => live && setState({ id, data }))
      .catch(() => live && setState({ id, failed: true }));
    return () => {
      live = false;
    };
  }, [id]);
  const mine = state?.id === id ? state : undefined;
  const d = mine?.data;

  const sayMeToo = async () => {
    if (!signedIn) return setMessage({ text: say("incMeTooSignIn"), ok: false });
    setBusy(true);
    setMessage(undefined);
    try {
      const result = await meToo(id);
      setMessage(result.duplicate ? { text: say("incMeTooAlready"), ok: false } : { text: say("incMeTooDone"), ok: true });
      void getPublicIncident(id).then((data) => setState({ id, data }));
    } catch (error) {
      const code = (error as { code?: string }).code;
      setMessage({
        text: code === "INCIDENT_CLOSED" ? say("incMeTooClosed") : code === "TOO_FAR" ? say("incMeTooFar") : say("incMeTooFailed"),
        ok: false,
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <View style={[shared.card, styles.card]} accessibilityLabel="Problem details">
      <View style={shared.row}>
        <View style={shared.flex}>
          <Text style={shared.title}>{categoryLabel(locale, d ? categoryOf(d.report_category) : null)}</Text>
          {d?.place_name ? <Text style={shared.meta}>⌖ {d.place_name}</Text> : null}
        </View>
        <Pressable onPress={onClose} accessibilityRole="button" accessibilityLabel={say("close")} hitSlop={10}>
          <Text style={styles.close}>✕</Text>
        </Pressable>
      </View>
      {!d && !mine?.failed && <Text style={shared.meta}>…</Text>}
      {mine?.failed && <Text style={shared.error}>{say("incLoadFailed")}</Text>}
      {d && (
        <>
          <View style={shared.row}>
            <Text style={styles.chip}>{say(STATUS_WORD[d.status] ?? "stReview")}</Text>
            <Text style={styles.chipMuted}>{say("incReports", { n: d.report_count })}</Text>
          </View>

          <Text style={shared.label}>{say("incTimeline")}</Text>
          {d.timeline.map((step, index) => (
            <View key={`${step.step}-${index}`} style={shared.row}>
              <Text style={[shared.meta, shared.flex]}>• {say(STEP_WORD[step.step] ?? "stepReported")}</Text>
              <Text style={shared.meta}>{day(step.at)}</Text>
            </View>
          ))}

          {d.responsible_office && (
            <Text style={shared.meta}>
              {say("incOffice")}: {d.responsible_office.name} {d.responsible_office.confirmed ? "" : say("incOfficeDraft")}
            </Text>
          )}
          {d.due_at && (
            <Text style={shared.meta}>
              {say("incDue")}: {day(d.due_at)}
            </Text>
          )}

          {d.after_photo && (
            <>
              <Text style={shared.label}>{say("incAfterPhoto")}</Text>
              <Image source={{ uri: d.after_photo.url }} style={styles.photo} resizeMode="cover" accessibilityLabel={say("incAfterPhoto")} />
            </>
          )}
          {d.photos.length > 0 && (
            <>
              <Text style={shared.label}>{say("incPhotos")}</Text>
              <View style={styles.photos}>
                {d.photos.map((p, index) => (
                  <Image key={index} source={{ uri: p.url }} style={styles.thumb} resizeMode="cover" accessibilityLabel={`${say("incPhotos")} ${index + 1}`} />
                ))}
              </View>
            </>
          )}
          {d.public_notes.length > 0 && (
            <>
              <Text style={shared.label}>{say("incNotes")}</Text>
              {d.public_notes.map((n, index) => (
                <Text key={index} style={shared.meta}>
                  {n.text} · {day(n.at)}
                </Text>
              ))}
            </>
          )}

          <View style={styles.summary} accessibilityLabel={say("incSummaryLabel")}>
            <Text style={styles.summaryTitle}>{say("incSummaryLabel")}</Text>
            <Text style={styles.summaryText}>{d.summary.text}</Text>
            <Text style={shared.meta}>{say("incSummaryNote")}</Text>
          </View>

          {d.status !== "RESOLVED" && <PrimaryButton label={say("incMeToo")} onPress={sayMeToo} disabled={busy} secondary />}
          {message && <Text style={message.ok ? shared.ok : shared.error}>{message.text}</Text>}
          {d.latitude !== null && d.longitude !== null && (
            <PrimaryButton label={say("incAvoid")} onPress={() => onAvoid({ lat: d.latitude as number, lon: d.longitude as number })} />
          )}
        </>
      )}
    </View>
  );
}

/** The report categories the server names in lower case, as the app's own codes. */
const categoryOf = (reportCategory: string): string =>
  ({ road_damage: "ROAD_DAMAGE", garbage: "GARBAGE", illegal_dumping: "ILLEGAL_DUMPING", waterlogging: "WATERLOGGING", obstruction: "ROAD_OBSTRUCTION", other: "OTHER" })[reportCategory] ?? "OTHER";

const styles = StyleSheet.create({
  card: { borderColor: "#c9d8d8" },
  close: { color: palette.muted, fontSize: 18, fontWeight: "700" },
  chip: { backgroundColor: palette.tealPale, color: palette.teal, borderRadius: 999, overflow: "hidden", paddingHorizontal: 10, paddingVertical: 3, fontSize: 12, fontWeight: "800" },
  chipMuted: { backgroundColor: "#eef2f2", color: palette.ink, borderRadius: 999, overflow: "hidden", paddingHorizontal: 10, paddingVertical: 3, fontSize: 12, fontWeight: "800" },
  photo: { width: "100%", height: 180, borderRadius: 12 },
  photos: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  thumb: { width: 110, height: 84, borderRadius: 10 },
  summary: { backgroundColor: "#f3f6f6", borderRadius: 12, padding: 10, gap: 4 },
  summaryTitle: { color: palette.muted, fontSize: 11, fontWeight: "800", letterSpacing: 0.6, textTransform: "uppercase" },
  summaryText: { color: palette.ink, fontSize: 14 },
});
