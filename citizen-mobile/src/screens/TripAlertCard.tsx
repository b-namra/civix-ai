import { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { followPlannedTrip } from "../account/api";
import { cleanTime, toggleDay, WEEKDAYS } from "../account/model";
import { PrimaryButton, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { HttpError } from "../report/queue";
import type { Stop, Vehicle } from "../routing/api";
import { shared, t } from "./shared";

const DAY_WORDS: TranslationKey[] = ["dayMon", "dayTue", "dayWed", "dayThu", "dayFri", "daySat", "daySun"];

/** "Alert me about this trip": the usual time and days (POST /alerts/subscriptions, kind PLANNED). */
export function TripAlertCard({ locale, from, to, vehicle, safer, signedIn }: { locale: Locale; from: Stop; to: Stop; vehicle: Vehicle; safer: boolean; signedIn: boolean }) {
  const say = t(locale);
  const [open, setOpen] = useState(false);
  const [time, setTime] = useState("08:00");
  const [days, setDays] = useState<number[]>([0, 1, 2, 3, 4]);
  const [state, setState] = useState<"idle" | "busy" | "saved" | "failed" | "no-route" | "bad-time">("idle");
  if (!open) return <PrimaryButton label={say("tripAlertButton")} onPress={() => setOpen(true)} secondary />;
  const save = async () => {
    const at = cleanTime(time);
    if (!at) return setState("bad-time");
    setState("busy");
    try {
      await followPlannedTrip(`${from.name} → ${to.name}`, { origin: { lat: from.lat, lon: from.lon }, destination: { lat: to.lat, lon: to.lon }, vehicle, mode: safer ? "SAFEST" : "FASTEST", departs_at: at, days });
      setState("saved");
    } catch (error) {
      setState(error instanceof HttpError && error.status === 422 ? "no-route" : "failed");
    }
  };
  return (
    <View style={shared.card} accessibilityLabel={say("tripAlertButton")}>
      <Text style={shared.title}>{say("tripAlertButton")}</Text>
      <Text style={shared.meta}>{say("tripAlertHelp")}</Text>
      {!signedIn ? (
        <Text style={shared.error}>{say("tripAlertSignIn")}</Text>
      ) : (
        <>
          <Text style={shared.label}>{say("tripAlertTime")}</Text>
          <TextInput style={shared.input} value={time} onChangeText={(v) => { setTime(v); setState("idle"); }} keyboardType="numbers-and-punctuation" maxLength={5} accessibilityLabel={say("tripAlertTime")} />
          <Text style={shared.label}>{say("tripAlertDays")}</Text>
          <View style={styles.days}>
            {WEEKDAYS.map((d) => (
              <Pressable key={d} accessibilityRole="checkbox" accessibilityState={{ checked: days.includes(d) }} onPress={() => { setDays(toggleDay(days, d)); setState("idle"); }} style={[styles.day, days.includes(d) && styles.dayOn]}>
                <Text style={days.includes(d) ? styles.dayTextOn : styles.dayText}>{say(DAY_WORDS[d]!)}</Text>
              </Pressable>
            ))}
          </View>
          {state === "saved" && <Text style={shared.ok}>{say("tripAlertSaved")}</Text>}
          {state === "failed" && <Text style={shared.error}>{say("tripAlertFailed")}</Text>}
          {state === "no-route" && <Text style={shared.error}>{say("tripAlertNoRoute")}</Text>}
          {state === "bad-time" && <Text style={shared.error}>{say("notifBadTime")}</Text>}
          <PrimaryButton label={say("tripAlertSave")} onPress={() => void save()} disabled={state === "busy" || state === "saved" || days.length === 0} />
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  days: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  day: { minHeight: 40, minWidth: 48, paddingHorizontal: 10, alignItems: "center", justifyContent: "center", borderRadius: 999, borderWidth: 1, borderColor: palette.line, backgroundColor: "#fff" },
  dayOn: { backgroundColor: palette.teal, borderColor: palette.teal },
  dayText: { color: palette.ink, fontWeight: "700", fontSize: 12 },
  dayTextOn: { color: "#fff", fontWeight: "800", fontSize: 12 },
});
