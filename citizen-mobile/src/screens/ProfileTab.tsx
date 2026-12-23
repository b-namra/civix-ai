import type { ReactNode } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SectionTitle, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { shared, t } from "./shared";

const SOON: [TranslationKey, TranslationKey][] = [
  ["soonSavedPlaces", "soonSavedPlacesHint"],
  ["soonNotifications", "soonNotificationsHint"],
  ["soonDelete", "soonDeleteHint"],
];

/** Profile: account, language, sign out (inside the account panel), privacy, and what is coming. */
export function ProfileTab({
  locale,
  onLocale,
  guest,
  accountPanel,
}: {
  locale: Locale;
  onLocale: (locale: Locale) => void;
  guest: boolean;
  accountPanel: ReactNode;
}) {
  const say = t(locale);
  return (
    <ScrollView style={shared.page} contentContainerStyle={shared.content}>
      <SectionTitle eyebrow={say("preferences")} title={say("profile")} />
      {guest && <Text style={shared.meta}>{say("profileGuest")}</Text>}
      {accountPanel}

      <View style={shared.card}>
        <Text style={shared.title}>{say("language")}</Text>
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
      </View>

      {SOON.map(([title, hint]) => (
        <View key={title} style={[shared.card, styles.soon]} accessibilityState={{ disabled: true }}>
          <View style={shared.row}>
            <Text style={[shared.title, shared.flex]}>{say(title)}</Text>
            <Text style={styles.badge}>{say("soonLabel")}</Text>
          </View>
          <Text style={shared.meta}>{say(hint)}</Text>
        </View>
      ))}

      <View style={shared.card}>
        <Text style={shared.title}>{say("privacyTitle")}</Text>
        <Text style={shared.meta}>{say("privacyNote")}</Text>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  lang: {
    flex: 1,
    minHeight: 46,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 12,
    borderWidth: 1,
    borderColor: palette.line,
    backgroundColor: "#fff",
  },
  langOn: { backgroundColor: palette.teal, borderColor: palette.teal },
  langText: { color: palette.ink, fontSize: 15, fontWeight: "700" },
  langTextOn: { color: "#fff", fontSize: 15, fontWeight: "800" },
  soon: { opacity: 0.7, borderStyle: "dashed" },
  badge: {
    alignSelf: "flex-start",
    paddingHorizontal: 8,
    paddingVertical: 2,
    borderRadius: 999,
    overflow: "hidden",
    backgroundColor: palette.tealPale,
    color: palette.teal,
    fontSize: 11,
    fontWeight: "800",
  },
});
