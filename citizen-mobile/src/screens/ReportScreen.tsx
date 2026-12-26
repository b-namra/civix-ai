import { useCallback, useEffect, useState } from "react";
import { Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { PrimaryButton, SectionTitle, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { capturePhoto } from "../report/capture";
import { readDeviceFix } from "../report/deviceLocation";
import { isLowAccuracy, type Fix, type FixResult } from "../report/location";
import { inAppCapture, stampLines, type PhotoCapture } from "../report/photoCapture";
import type { SendResult } from "../useReports";
import { inLocale, type StoredReport } from "../report/queue";
import { outsideServiceArea } from "../account/model";
import type { MyReport } from "../report/status";
import { GeoMap } from "../components/GeoMap";
import { PhotoAiCard, aiPending } from "./PhotoAiCard";
import { reportCategories, shared, SignInPrompt, t } from "./shared";

type Step = "form" | "sending" | "done";

const gpsError: Record<string, TranslationKey> = {
  denied: "gpsDenied",
  services_off: "gpsServicesOff",
  timeout: "gpsTimeout",
  unavailable: "gpsUnavailable",
};

export function ReportScreen({
  locale,
  signedIn,
  demo,
  submit,
  onOpenAccount,
  onViewMine,
  mine,
  onRefresh,
}: {
  locale: Locale;
  signedIn: boolean;
  demo: boolean;
  submit: (report: StoredReport) => Promise<SendResult>;
  onOpenAccount: () => void;
  onViewMine: () => void;
  /** The signed-in person's reports, to find this one's photo check. */
  mine: MyReport[];
  onRefresh: () => Promise<void>;
}) {
  const say = t(locale);
  const [step, setStep] = useState<Step>("form");
  const [clientId, setClientId] = useState(newClientId);
  const [photo, setPhoto] = useState<{ uri: string; mimeType: string }>();
  const [capturedAt, setCapturedAt] = useState<string>();
  const [photoCapture, setPhotoCapture] = useState<PhotoCapture>();
  const [photoProblem, setPhotoProblem] = useState<TranslationKey>();
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("ROAD_DAMAGE");
  const [fix, setFix] = useState<FixResult | "finding">("finding");
  const [result, setResult] = useState<SendResult>();
  // Where the report goes: the phone's GPS, or a pin the person drops on the map.
  const [where, setWhere] = useState<"gps" | "pin">("gps");
  const [pin, setPin] = useState<{ lat: number; lon: number; at: number }>();

  // First reading when the screen opens; the state starts as "finding".
  useEffect(() => {
    let live = true;
    void readDeviceFix().then((value) => live && setFix(value));
    return () => {
      live = false;
    };
  }, []);
  const findPosition = useCallback(async () => {
    setFix("finding");
    setFix(await readDeviceFix());
  }, []);

  // After a report is sent, look for the photo check's answer for a minute.
  const sentOk = step === "done" && result?.state === "sent";
  const sentReport = mine.find((item) => item.clientId === clientId);
  const waiting = sentOk && Boolean(photo) && (!sentReport || aiPending(sentReport.photoAi));
  useEffect(() => {
    if (!waiting) return;
    let tries = 0;
    const timer = setInterval(() => {
      tries += 1;
      void onRefresh();
      if (tries >= 12) clearInterval(timer);
    }, 5000);
    return () => clearInterval(timer);
  }, [waiting, onRefresh]);

  const pick = async (camera: boolean) => {
    setPhotoProblem(undefined);
    const picked = await capturePhoto(camera, clientId);
    if (picked.ok) {
      const at = new Date();
      setPhoto(picked.photo);
      setCapturedAt(at.toISOString());
      if (!camera) {
        setPhotoCapture({ source: "upload" });
        return;
      }
      // Taken with the app's camera: keep its time now, then a fresh GPS reading. The photo never waits for it.
      setPhotoCapture(inAppCapture(at, undefined));
      setFix("finding");
      const reading = await readDeviceFix();
      setFix(reading);
      if (reading.ok) {
        setPhotoCapture(inAppCapture(at, reading.fix));
        // The report pin follows where the photo was taken; the person can still drop a pin elsewhere.
        setWhere("gps");
      }
    } else if (picked.reason === "unsupported") setPhotoProblem("photoUnsupported");
    else if (picked.reason === "failed") setPhotoProblem("photoFailed");
  };

  const gpsPosition: Fix | undefined = typeof fix === "object" && fix.ok ? fix.fix : undefined;
  const position: Fix | undefined =
    where === "pin"
      ? pin && { latitude: pin.lat, longitude: pin.lon, accuracyM: null, timestamp: pin.at }
      : gpsPosition;
  const enoughToSend = Boolean(photo) || description.trim().length >= 4;

  const send = async () => {
    if (!position) return;
    setStep("sending");
    const outcome = await submit({
      clientId,
      category,
      description: description.trim(),
      latitude: position.latitude,
      longitude: position.longitude,
      accuracyM: position.accuracyM,
      observedAt: capturedAt ?? new Date(position.timestamp).toISOString(),
      photo,
      photoCapture,
    });
    setResult(outcome);
    setStep("done");
  };

  const again = () => {
    setClientId(newClientId());
    setPhoto(undefined);
    setCapturedAt(undefined);
    setPhotoCapture(undefined);
    setDescription("");
    setResult(undefined);
    setPin(undefined);
    setWhere("gps");
    setStep("form");
    void findPosition();
  };

  if (step === "sending")
    return (
      <View style={styles.center}>
        <Text style={styles.mark}>◎</Text>
        <Text style={shared.title}>{say("sending")}</Text>
      </View>
    );

  if (step === "done" && result) {
    const sent = result.state === "sent";
    const title = sent
      ? say("resultSentTitle")
      : result.reason === "rejected"
        ? say("resultRejectedTitle")
        : say("resultQueuedTitle");
    return (
      <ScrollView style={shared.page} contentContainerStyle={shared.content}>
        <View style={[styles.badge, sent ? styles.badgeOk : styles.badgeWait]}>
          <Text style={styles.badgeMark}>{sent ? "✓" : "…"}</Text>
        </View>
        <SectionTitle title={title} />
        <Text style={shared.intro}>
          {sent
            ? say("resultSentBody")
            : result.reason === "sign_in"
              ? say("signInToSend")
              : result.reason === "rejected"
                ? inLocale(result.detail ?? "", locale)
                : say("resultQueuedBody")}
        </Text>
        {sent && result.demo && <Text style={shared.error}>{say("resultDemo")}</Text>}
        {!signedIn && !(sent && result.demo) && <SignInPrompt locale={locale} onPress={onOpenAccount} />}
        {sent && !result.demo && photo && (
          sentReport?.photoAi ? (
            <PhotoAiCard locale={locale} ai={sentReport.photoAi} />
          ) : (
            <Text style={shared.meta}>{say("aiPending")}</Text>
          )
        )}
        <PrimaryButton label={say("viewMyReports")} onPress={onViewMine} />
        <PrimaryButton label={say("reportAnother")} onPress={again} secondary />
      </ScrollView>
    );
  }

  const gps =
    fix === "finding" ? (
      <Text style={shared.meta}>{say("gpsFinding")}</Text>
    ) : fix.ok ? (
      <>
        <Text style={shared.ok}>{say("gpsFound", { m: Math.round(fix.fix.accuracyM ?? 0) })}</Text>
        {isLowAccuracy(fix.fix) && (
          <Text style={shared.meta}>{say("gpsLow", { m: Math.round(fix.fix.accuracyM ?? 0) })}</Text>
        )}
      </>
    ) : (
      <Text style={shared.error}>{say(gpsError[fix.reason] ?? "gpsUnavailable")}</Text>
    );

  return (
    <ScrollView style={shared.page} contentContainerStyle={shared.content} keyboardShouldPersistTaps="handled">
      <SectionTitle eyebrow={say("report")} title={say("reportIssue")} />
      <Text style={shared.intro}>{say("reportIntro")}</Text>
      {!signedIn && <SignInPrompt locale={locale} onPress={onOpenAccount} compact />}

      <View style={styles.photoBox}>
        {photo ? (
          <>
            <Image source={{ uri: photo.uri }} style={styles.photo} resizeMode="cover" />
            {photoCapture?.source === "in_app" && (
              <View style={styles.stamp} pointerEvents="none" testID="photo-stamp">
                {stampLines(photoCapture, locale).map((line) => (
                  <Text key={line} style={styles.stampText}>{line}</Text>
                ))}
              </View>
            )}
          </>
        ) : (
          <Text style={shared.meta}>{say("photoNone")}</Text>
        )}
      </View>
      {photo && <Text style={shared.ok}>{say("photoCleaned")}</Text>}
      <Text style={shared.meta}>{say("photoHint")}</Text>
      {photoProblem && <Text style={shared.error}>{say(photoProblem)}</Text>}
      <View style={shared.row}>
        <View style={shared.flex}>
          <PrimaryButton label={say("takePhoto")} onPress={() => pick(true)} />
        </View>
        <View style={shared.flex}>
          <PrimaryButton label={say("chooseMedia")} onPress={() => pick(false)} secondary />
        </View>
      </View>

      <Text style={shared.label}>{say("categoryLabel")}</Text>
      <View style={styles.chips}>
        {reportCategories.map(([code, key]) => (
          <Pressable
            key={code}
            onPress={() => setCategory(code)}
            accessibilityRole="radio"
            accessibilityState={{ selected: category === code }}
            style={[styles.chip, category === code && styles.chipOn]}
          >
            <Text style={category === code ? styles.chipTextOn : styles.chipText}>{say(key)}</Text>
          </Pressable>
        ))}
      </View>

      <Text style={shared.label}>{say("describeLabel")}</Text>
      <TextInput
        value={description}
        onChangeText={setDescription}
        placeholder={say("describePlaceholder")}
        placeholderTextColor="#839197"
        multiline
        maxLength={320}
        style={[shared.input, { minHeight: 70 }]}
      />

      <Text style={shared.label}>{say("reportWhere")}</Text>
      <View style={styles.chips}>
        {(["gps", "pin"] as const).map((choice) => (
          <Pressable
            key={choice}
            onPress={() => setWhere(choice)}
            accessibilityRole="radio"
            accessibilityState={{ selected: where === choice }}
            style={[styles.chip, where === choice && styles.chipOn]}
          >
            <Text style={where === choice ? styles.chipTextOn : styles.chipText}>
              {say(choice === "gps" ? "whereGps" : "wherePin")}
            </Text>
          </Pressable>
        ))}
      </View>
      {where === "gps" ? (
        <View style={shared.card}>
          <Text style={shared.title}>⌖ {say("gpsTitle")}</Text>
          {gps}
          {fix !== "finding" && (!fix.ok || isLowAccuracy(fix.fix)) && (
            <PrimaryButton label={say("gpsRetry")} onPress={findPosition} secondary />
          )}
        </View>
      ) : (
        <View style={shared.card}>
          <Text style={shared.meta}>
            {pin ? say("pinPlaced", { lat: pin.lat.toFixed(4), lon: pin.lon.toFixed(4) }) : say("pinDrop")}
          </Text>
          <View style={styles.pinMap}>
            <GeoMap
              label="Report location map"
              pins={pin ? [{ id: "pin", lat: pin.lat, lon: pin.lon, color: "#d92d3a" }] : []}
              user={gpsPosition && { lat: gpsPosition.latitude, lon: gpsPosition.longitude }}
              fit={pin ? [pin.lon - 0.004, pin.lat - 0.004, pin.lon + 0.004, pin.lat + 0.004] : gpsPosition ? [gpsPosition.longitude - 0.01, gpsPosition.latitude - 0.01, gpsPosition.longitude + 0.01, gpsPosition.latitude + 0.01] : null}
              fitKey={gpsPosition ? "gps" : "none"}
              onPress={(at) => setPin({ ...at, at: Date.now() })}
            />
          </View>
        </View>
      )}

      {!position && <Text style={shared.meta}>{say("needLocation")}</Text>}
      {position && outsideServiceArea(position.latitude, position.longitude) && <Text style={shared.error}>{say("outsideArea")}</Text>}
      {!enoughToSend && <Text style={shared.meta}>{say("needPhotoOrText")}</Text>}
      <PrimaryButton label={say("sendReport")} onPress={send} disabled={!position || !enoughToSend} />
    </ScrollView>
  );
}

function newClientId(): string {
  return `civix-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

const styles = StyleSheet.create({
  center: { flex: 1, alignItems: "center", justifyContent: "center", gap: 8 },
  mark: { color: palette.teal, fontSize: 44 },
  photoBox: {
    height: 190,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: palette.line,
    borderStyle: "dashed",
    backgroundColor: "#fff",
    alignItems: "center",
    justifyContent: "center",
    overflow: "hidden",
  },
  photo: { width: "100%", height: "100%" },
  stamp: { position: "absolute", left: 0, right: 0, bottom: 0, paddingHorizontal: 8, paddingVertical: 6, backgroundColor: "rgba(0,0,0,0.6)" },
  stampText: { color: "#fff", fontSize: 12, fontWeight: "600" },
  pinMap: { height: 240, borderRadius: 12, overflow: "hidden" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  chip: {
    borderWidth: 1,
    borderColor: palette.line,
    borderRadius: 999,
    paddingHorizontal: 12,
    paddingVertical: 8,
    backgroundColor: "#fff",
  },
  chipOn: { backgroundColor: palette.teal, borderColor: palette.teal },
  chipText: { color: palette.ink, fontSize: 13, fontWeight: "700" },
  chipTextOn: { color: "#fff", fontSize: 13, fontWeight: "800" },
  badge: { width: 54, height: 54, borderRadius: 27, alignItems: "center", justifyContent: "center" },
  badgeOk: { backgroundColor: palette.green },
  badgeWait: { backgroundColor: palette.amber },
  badgeMark: { color: "#fff", fontSize: 26, fontWeight: "800" },
});
