import { useState, type ReactNode } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SectionTitle, palette } from "../components/ui";
import type { Locale } from "../i18n";
import { DeleteAccountCard, NotificationSettingsCard, SavedPlacesCard } from "./AccountExtras";
import { ContentScreen } from "./ContentScreen";
import { shared, t } from "./shared";

/** Profile: account, language, sign out (inside the account panel), privacy, and what is coming. */
export function ProfileTab({
  locale,
  onLocale,
  guest,
  signedIn,
  onDeleted,
  accountPanel,
}: {
  locale: Locale;
  onLocale: (locale: Locale) => void;
  guest: boolean;
  signedIn: boolean;
  /** The account was erased on the server: sign out here too. */
  onDeleted: () => void;
  accountPanel: ReactNode;
}) {
  const say = t(locale);
  const [page, setPage] = useState<"help" | "about" | null>(null);
  if (page) return <ContentScreen locale={locale} pageKey={page} onBack={() => setPage(null)} />;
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

      {signedIn && <SavedPlacesCard locale={locale} />}
      {signedIn && <NotificationSettingsCard locale={locale} />}

      <View style={[shared.card, shared.row]}>
        {(["help", "about"] as const).map((key) => (
          <Pressable key={key} onPress={() => setPage(key)} accessibilityRole="link" style={{ minHeight: 44, justifyContent: "center" }}>
            <Text style={{ color: palette.teal, fontWeight: "800", fontSize: 15 }}>{say(key === "help" ? "helpLink" : "aboutLink")}</Text>
          </Pressable>
        ))}
      </View>

      <View style={shared.card}>
        <Text style={shared.title}>{say("privacyTitle")}</Text>
        <Text style={shared.meta}>{say("privacyNote")}</Text>
      </View>
      {signedIn && <DeleteAccountCard locale={locale} onDeleted={onDeleted} />}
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
});
