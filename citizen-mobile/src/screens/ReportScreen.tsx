import { useCallback, useEffect, useState } from "react";
import { Image, Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { PrimaryButton, SectionTitle, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { capturePhoto } from "../report/capture";
import { readDeviceFix } from "../report/deviceLocation";
import { isLowAccuracy, type Fix, type FixResult } from "../report/location";
import type { SendResult } from "../useReports";
import type { StoredReport } from "../report/queue";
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
}: {
  locale: Locale;
  signedIn: boolean;
  demo: boolean;
  submit: (report: StoredReport) => Promise<SendResult>;
  onOpenAccount: () => void;
  onViewMine: () => void;
}) {
  const say = t(locale);
  const [step, setStep] = useState<Step>("form");
  const [clientId, setClientId] = useState(newClientId);
  const [photo, setPhoto] = useState<{ uri: string; mimeType: string }>();
  const [capturedAt, setCapturedAt] = useState<string>();
  const [photoProblem, setPhotoProblem] = useState<TranslationKey>();
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("ROAD_DAMAGE");
  const [fix, setFix] = useState<FixResult | "finding">("finding");
  const [result, setResult] = useState<SendResult>();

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

  const pick = async (camera: boolean) => {
    setPhotoProblem(undefined);
    const picked = await capturePhoto(camera, clientId);
    if (picked.ok) {
      setPhoto(picked.photo);
      setCapturedAt(new Date().toISOString());
    } else if (picked.reason === "unsupported") setPhotoProblem("photoUnsupported");
    else if (picked.reason === "failed") setPhotoProblem("photoFailed");
  };

  const position: Fix | undefined = typeof fix === "object" && fix.ok ? fix.fix : undefined;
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
    });
    setResult(outcome);
    setStep("done");
  };

  const again = () => {
    setClientId(newClientId());
    setPhoto(undefined);
    setCapturedAt(undefined);
    setDescription("");
    setResult(undefined);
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
                ? (result.detail ?? "")
                : say("resultQueuedBody")}
        </Text>
        {sent && result.demo && <Text style={shared.error}>{say("resultDemo")}</Text>}
        {!signedIn && !(sent && result.demo) && <SignInPrompt locale={locale} onPress={onOpenAccount} />}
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
          <Image source={{ uri: photo.uri }} style={styles.photo} resizeMode="cover" />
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

      <View style={shared.card}>
        <Text style={shared.title}>⌖ {say("gpsTitle")}</Text>
        {gps}
        {fix !== "finding" && !fix.ok && (
          <PrimaryButton label={say("gpsRetry")} onPress={findPosition} secondary />
        )}
        {fix !== "finding" && fix.ok && isLowAccuracy(fix.fix) && (
          <PrimaryButton label={say("gpsRetry")} onPress={findPosition} secondary />
        )}
      </View>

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
