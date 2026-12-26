import { useState, type ReactNode } from "react";
import { ScrollView, Text, View } from "react-native";
import { PrimaryButton, SectionTitle } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import type { Overview } from "../overview/model";
import { enablePush, type PushResult } from "../push";
import { phonePushDeps } from "../pushPhone";
import { shared, t } from "./shared";

const PUSH_WORDS: Record<PushResult, TranslationKey> = {
  on: "pushOn",
  denied: "pushDenied",
  unsupported: "pushWeb",
  needs_account: "myAlertsSignIn",
  failed: "pushFailed",
};

/** Alerts: official alerts for everyone, then the person's own alerts and followed areas. */
export function AlertsTab({
  locale,
  overview,
  signedIn,
  mine,
}: {
  locale: Locale;
  overview?: Overview;
  signedIn: boolean;
  /** The "my alerts" section (follow an area, the list). */
  mine: ReactNode;
}) {
  const say = t(locale);
  const [push, setPush] = useState<PushResult>();
  const [busy, setBusy] = useState(false);
  const official = overview?.warnings.official_alerts ?? [];

  // The permission prompt appears only when the person taps this, never at launch.
  const turnOn = async () => {
    setBusy(true);
    setPush(await enablePush(phonePushDeps(signedIn), locale));
    setBusy(false);
  };

  return (
    <ScrollView style={shared.page} contentContainerStyle={shared.content}>
      <SectionTitle eyebrow={say("alerts")} title={say("alertsOfficial")} />
      {official.length === 0 ? (
        <Text style={shared.meta}>{say("alertsOfficialNone")}</Text>
      ) : (
        official.map((alert) => (
          <View key={alert.id} style={shared.card}>
            <Text style={shared.title}>{alert.title}</Text>
            {alert.body ? <Text style={shared.meta}>{alert.body}</Text> : null}
            <Text style={shared.meta}>{new Date(alert.issued_at).toLocaleString()}</Text>
          </View>
        ))
      )}

      <View style={shared.card}>
        <Text style={shared.title}>{say("pushTitle")}</Text>
        <Text style={shared.meta}>{say("pushBody")}</Text>
        {push && <Text style={push === "on" ? shared.ok : shared.error}>{say(PUSH_WORDS[push])}</Text>}
        <PrimaryButton label={say("pushEnable")} onPress={turnOn} disabled={busy || push === "on"} />
      </View>

      <Text style={shared.meta}>{say("followHint")}</Text>
      {mine}
    </ScrollView>
  );
}
