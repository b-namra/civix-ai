import { useState } from "react";
import { Pressable, StyleSheet, Switch, Text, TextInput, View } from "react-native";
import { PrimaryButton, palette } from "../components/ui";
import { addPlace, deleteAccount, getSettings, listPlaces, putSettings, removePlace } from "../account/api";
import { cleanTime, deleteReady, quietHoursOn, type NotificationSettings, type PlaceKind, type SavedPlace } from "../account/model";
import { useRemote } from "../account/useRemote";
import type { Locale, TranslationKey } from "../i18n";
import { HttpError } from "../report/queue";
import { usePlaceSearch } from "../routing/usePlaceSearch";
import type { Place } from "../routing/api";
import { shared, t } from "./shared";

const KIND_WORD: Record<PlaceKind, TranslationKey> = { HOME: "placeHome", WORK: "placeWork", OTHER: "placeOther" };

/** Home, work and other places (GET/POST/DELETE /me/places). */
export function SavedPlacesCard({ locale }: { locale: Locale }) {
  const say = t(locale);
  const places = useRemote<SavedPlace[]>(listPlaces);
  const [kind, setKind] = useState<PlaceKind>("HOME");
  const [name, setName] = useState("");
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState<Place>();
  const [problem, setProblem] = useState<TranslationKey>();
  const [busy, setBusy] = useState(false);
  const found = usePlaceSearch(picked ? "" : query);
  const save = async () => {
    if (!picked) return;
    setBusy(true);
    setProblem(undefined);
    try {
      await addPlace({ name: name.trim() || (kind === "OTHER" ? picked.name : say(KIND_WORD[kind])), kind, lat: picked.lat, lon: picked.lon, address: picked.label });
      setPicked(undefined);
      setQuery("");
      setName("");
      places.reload();
    } catch (error) {
      setProblem(error instanceof HttpError && error.status === 409 ? "placeTooMany" : "placeFailed");
    } finally {
      setBusy(false);
    }
  };
  const list = places.data ?? [];
  return (
    <View style={shared.card} accessibilityLabel={say("placesTitle")}>
      <Text style={shared.title}>{say("placesTitle")}</Text>
      <Text style={shared.meta}>{say("placesHelp")}</Text>
      {places.failed ? (
        <Text style={shared.error}>{say("loadFailedHere")}</Text>
      ) : list.length === 0 && places.data ? (
        <Text style={shared.meta}>{say("placesNone")}</Text>
      ) : (
        list.map((p) => (
          <View key={p.id} style={shared.row}>
            <View style={shared.flex}>
              <Text style={shared.title}>{p.name}</Text>
              <Text style={shared.meta}>{say(KIND_WORD[p.kind])}{p.address ? ` · ${p.address}` : ""}</Text>
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={`${say("placeRemove")} ${p.name}`}
              onPress={() => void removePlace(p.id).then(places.reload, places.reload)}
              style={styles.link}
            >
              <Text style={styles.linkText}>{say("placeRemove")}</Text>
            </Pressable>
          </View>
        ))
      )}
      <View style={shared.row}>
        {(["HOME", "WORK", "OTHER"] as const).map((k) => (
          <Pressable key={k} onPress={() => setKind(k)} accessibilityRole="radio" accessibilityState={{ selected: kind === k }} style={[styles.chip, kind === k && styles.chipOn]}>
            <Text style={kind === k ? styles.chipTextOn : styles.chipText}>{say(KIND_WORD[k])}</Text>
          </Pressable>
        ))}
      </View>
      {kind === "OTHER" && <TextInput style={shared.input} placeholder={say("placeName")} value={name} onChangeText={setName} maxLength={60} />}
      <TextInput
        style={shared.input}
        placeholder={say("placeFind")}
        accessibilityLabel={say("placeFind")}
        value={picked ? picked.name : query}
        onChangeText={(text) => {
          setPicked(undefined);
          setQuery(text);
        }}
      />
      {!picked &&
        found.places.slice(0, 5).map((p) => (
          <Pressable key={p.id} onPress={() => setPicked(p)} style={styles.result} accessibilityRole="button">
            <Text style={shared.title}>{p.name}</Text>
            <Text style={shared.meta}>{p.label}</Text>
          </Pressable>
        ))}
      {!picked && <Text style={shared.meta}>{say("placeNeedSpot")}</Text>}
      {problem && <Text style={shared.error}>{say(problem)}</Text>}
      <PrimaryButton label={say("placeSave")} onPress={() => void save()} disabled={!picked || busy || (kind === "OTHER" && !name.trim())} />
    </View>
  );
}

/** Which alerts to get and when the phone stays silent (GET/PUT /me/notification-settings). */
export function NotificationSettingsCard({ locale }: { locale: Locale }) {
  const say = t(locale);
  const remote = useRemote<NotificationSettings>(getSettings);
  if (remote.failed)
    return (
      <View style={shared.card}>
        <Text style={shared.title}>{say("notifTitle")}</Text>
        <Text style={shared.error}>{say("loadFailedHere")}</Text>
      </View>
    );
  if (!remote.data)
    return (
      <View style={shared.card}>
        <Text style={shared.title}>{say("notifTitle")}</Text>
      </View>
    );
  return <SettingsForm key={JSON.stringify(remote.data)} locale={locale} initial={remote.data} />;
}

function Toggle({ label, value, onChange }: { label: string; value: boolean; onChange: (value: boolean) => void }) {
  return (
    <View style={[shared.row, styles.toggle]}>
      <Text style={[shared.title, shared.flex]}>{label}</Text>
      <Switch value={value} onValueChange={onChange} accessibilityLabel={label} trackColor={{ true: palette.teal, false: palette.line }} />
    </View>
  );
}

function SettingsForm({ locale, initial }: { locale: Locale; initial: NotificationSettings }) {
  const say = t(locale);
  const [draft, setDraft] = useState(initial);
  const [message, setMessage] = useState<TranslationKey>();
  const [busy, setBusy] = useState(false);
  const change = (next: NotificationSettings) => {
    setDraft(next);
    setMessage(undefined);
  };
  const quiet = draft.quiet_hours;
  const save = async () => {
    if (quiet && (!cleanTime(quiet.start) || !cleanTime(quiet.end))) return setMessage("notifBadTime");
    setBusy(true);
    try {
      const body = quiet ? { ...draft, quiet_hours: { ...quiet, start: cleanTime(quiet.start)!, end: cleanTime(quiet.end)! } } : draft;
      setDraft(await putSettings(body));
      setMessage("notifSaved");
    } catch {
      setMessage("notifFailed");
    } finally {
      setBusy(false);
    }
  };
  const kinds: [keyof NotificationSettings["alerts"], TranslationKey][] = [
    ["road_reports", "notifRoad"],
    ["official", "notifOfficial"],
    ["rain", "notifRain"],
    ["report_updates", "notifReports"],
  ];
  return (
    <View style={shared.card} accessibilityLabel={say("notifTitle")}>
      <Text style={shared.title}>{say("notifTitle")}</Text>
      <Text style={shared.meta}>{say("notifHelp")}</Text>
      <Toggle label={say("notifPush")} value={draft.push_enabled} onChange={(v) => change({ ...draft, push_enabled: v })} />
      {kinds.map(([key, word]) => (
        <Toggle key={key} label={say(word)} value={draft.alerts[key]} onChange={(v) => change({ ...draft, alerts: { ...draft.alerts, [key]: v } })} />
      ))}
      <Toggle label={say("notifQuiet")} value={!!quiet} onChange={(v) => change({ ...draft, quiet_hours: v ? quietHoursOn() : null })} />
      {quiet && (
        <>
          <View style={shared.row}>
            <View style={shared.flex}>
              <Text style={shared.label}>{say("notifFrom")}</Text>
              <TextInput style={shared.input} value={quiet.start} onChangeText={(v) => change({ ...draft, quiet_hours: { ...quiet, start: v } })} keyboardType="numbers-and-punctuation" maxLength={5} />
            </View>
            <View style={shared.flex}>
              <Text style={shared.label}>{say("notifTo")}</Text>
              <TextInput style={shared.input} value={quiet.end} onChangeText={(v) => change({ ...draft, quiet_hours: { ...quiet, end: v } })} keyboardType="numbers-and-punctuation" maxLength={5} />
            </View>
          </View>
          <Toggle label={say("notifAllowOfficial")} value={quiet.allow_official} onChange={(v) => change({ ...draft, quiet_hours: { ...quiet, allow_official: v } })} />
        </>
      )}
      {message && <Text style={message === "notifSaved" ? shared.ok : shared.error}>{say(message)}</Text>}
      <PrimaryButton label={say("notifSave")} onPress={() => void save()} disabled={busy} />
    </View>
  );
}

/** Explain, ask for the password and the typed phrase, erase, then sign out (DELETE /me). */
export function DeleteAccountCard({ locale, onDeleted }: { locale: Locale; onDeleted: () => void }) {
  const say = t(locale);
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<TranslationKey>();
  const run = async () => {
    setBusy(true);
    setProblem(undefined);
    try {
      await deleteAccount(password);
      onDeleted();
    } catch (error) {
      setProblem(error instanceof HttpError && (error.status === 403 || error.code === "LOGIN_FAILED") ? "deleteWrongPassword" : "deleteFailed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <View style={[shared.card, styles.danger]} accessibilityLabel={say("deleteTitle")}>
      <Text style={[shared.title, { color: palette.red }]}>{say("deleteTitle")}</Text>
      <Text style={shared.meta}>{say("deleteExplain")}</Text>
      {!open ? (
        <PrimaryButton label={say("deleteStart")} onPress={() => setOpen(true)} secondary />
      ) : (
        <>
          <Text style={shared.label}>{say("deletePassword")}</Text>
          <TextInput style={shared.input} secureTextEntry autoCapitalize="none" value={password} onChangeText={setPassword} accessibilityLabel={say("deletePassword")} />
          <Text style={shared.label}>{say("deleteTypeIt")}</Text>
          <TextInput style={shared.input} autoCapitalize="characters" autoCorrect={false} value={typed} onChangeText={setTyped} accessibilityLabel={say("deleteTypeIt")} />
          {problem && <Text style={shared.error}>{say(problem)}</Text>}
          <PrimaryButton label={say("deleteConfirm")} onPress={() => void run()} disabled={!deleteReady(password, typed) || busy} />
          <PrimaryButton
            label={say("deleteCancel")}
            secondary
            onPress={() => {
              setOpen(false);
              setPassword("");
              setTyped("");
              setProblem(undefined);
            }}
          />
        </>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  link: { minHeight: 44, justifyContent: "center", paddingHorizontal: 8 },
  linkText: { color: palette.red, fontWeight: "800", fontSize: 13 },
  chip: { flex: 1, minHeight: 40, alignItems: "center", justifyContent: "center", borderRadius: 999, borderWidth: 1, borderColor: palette.line, backgroundColor: "#fff" },
  chipOn: { backgroundColor: palette.teal, borderColor: palette.teal },
  chipText: { color: palette.ink, fontWeight: "700", fontSize: 13 },
  chipTextOn: { color: "#fff", fontWeight: "800", fontSize: 13 },
  result: { paddingVertical: 8, borderBottomWidth: 1, borderBottomColor: palette.line },
  toggle: { alignItems: "center", minHeight: 44 },
  danger: { borderColor: "#f3c4c8" },
});
