import { useState, type ReactNode } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { PrimaryButton, palette } from "../components/ui";
import type { Locale } from "../i18n";
import { askForLocation } from "../report/deviceLocation";
import { shared, t } from "./shared";

type Step = "language" | "location" | "account";
const ORDER: Step[] = ["language", "location", "account"];

/**
 * First launch: language, why we want location (then the system prompt), and how to start:
 * sign up, sign in, or carry on as a guest who can look but not report.
 */
export function Onboarding({
  locale,
  onLocale,
  accountPanel,
  signedIn,
  onFinish,
}: {
  locale: Locale;
  onLocale: (locale: Locale) => void;
  /** The sign-in / sign-up form. */
  accountPanel: ReactNode;
  signedIn: boolean;
  onFinish: (guest: boolean) => void;
}) {
  const say = t(locale);
  const [step, setStep] = useState<Step>("language");
  const [location, setLocation] = useState<"unknown" | "granted" | "denied">("unknown");
  const [form, setForm] = useState(false);
  const index = ORDER.indexOf(step);
  const next = () => setStep(ORDER[index + 1] ?? "account");

  return (
    <ScrollView style={shared.page} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
      <Text style={styles.mark}>◎</Text>
      <Text style={shared.meta}>{say("obStep", { n: index + 1, total: ORDER.length })}</Text>

      {step === "language" && (
        <>
          <Text style={styles.title}>{say("obWelcomeTitle")}</Text>
          <Text style={shared.intro}>{say("obWelcomeBody")}</Text>
          <Text style={shared.label}>{say("obLanguageTitle")}</Text>
          <View style={shared.row}>
            {(["en", "ne"] as const).map((item) => (
              <Pressable
                key={item}
                onPress={() => onLocale(item)}
                accessibilityRole="radio"
                accessibilityState={{ selected: locale === item }}
                style={[styles.lang, locale === item && styles.langOn]}
              >
                <Text style={locale === item ? styles.langTextOn : styles.langText}>{item === "en" ? "English" : "नेपाली"}</Text>
              </Pressable>
            ))}
          </View>
          <Text style={shared.meta}>{say("obLanguageHint")}</Text>
          <PrimaryButton label={say("obNext")} onPress={next} />
        </>
      )}

      {step === "location" && (
        <>
          <Text style={styles.title}>{say("obLocationTitle")}</Text>
          <Text style={shared.intro}>{say("obLocationBody")}</Text>
          {location === "granted" && <Text style={shared.ok}>{say("obLocationDone")}</Text>}
          {location === "denied" && <Text style={shared.meta}>{say("obLocationDenied")}</Text>}
          {location === "unknown" ? (
            <>
              <PrimaryButton
                label={say("obLocationAllow")}
                onPress={async () => {
                  setLocation(await askForLocation());
                  next();
                }}
              />
              <PrimaryButton label={say("obLocationSkip")} onPress={next} secondary />
            </>
          ) : (
            <PrimaryButton label={say("obNext")} onPress={next} />
          )}
          <Pressable onPress={() => setStep("language")} accessibilityRole="button">
            <Text style={styles.back}>← {say("obBack")}</Text>
          </Pressable>
        </>
      )}

      {step === "account" && (
        <>
          <Text style={styles.title}>{say("obAccountTitle")}</Text>
          {!form ? (
            <>
              <PrimaryButton label={say("obSignUp")} onPress={() => setForm(true)} />
              <PrimaryButton label={say("signIn")} onPress={() => setForm(true)} secondary />
              <PrimaryButton label={say("obGuest")} onPress={() => onFinish(true)} secondary />
              <Text style={shared.meta}>{say("obGuestNote")}</Text>
            </>
          ) : signedIn ? (
            <PrimaryButton label={say("obNext")} onPress={() => onFinish(false)} />
          ) : (
            <>
              {accountPanel}
              <PrimaryButton label={say("obGuest")} onPress={() => onFinish(true)} secondary />
            </>
          )}
          <Pressable onPress={() => (form ? setForm(false) : setStep("location"))} accessibilityRole="button">
            <Text style={styles.back}>← {say("obBack")}</Text>
          </Pressable>
        </>
      )}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: { padding: 24, paddingTop: 40, gap: 14 },
  mark: { color: palette.teal, fontSize: 48 },
  title: { color: palette.ink, fontSize: 26, fontWeight: "800", letterSpacing: -0.4 },
  lang: {
    flex: 1,
    minHeight: 52,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 14,
    borderWidth: 1,
    borderColor: palette.line,
    backgroundColor: "#fff",
  },
  langOn: { backgroundColor: palette.teal, borderColor: palette.teal },
  langText: { color: palette.ink, fontSize: 16, fontWeight: "700" },
  langTextOn: { color: "#fff", fontSize: 16, fontWeight: "800" },
  back: { color: palette.teal, fontWeight: "700", fontSize: 14, paddingVertical: 8 },
});
