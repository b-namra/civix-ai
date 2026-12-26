import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import type { useAlerts } from "../alerts/useAlerts";
import { alertInForce } from "../alerts/api";
import { PrimaryButton, SectionTitle } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { readDeviceFix } from "../report/deviceLocation";
import { shared, t } from "./shared";

/** Personal alerts from `GET /alerts`, and the areas they come from. */
export function MyAlerts({
  locale,
  signedIn,
  alerts,
  onOpenAccount,
}: {
  locale: Locale;
  signedIn: boolean;
  alerts: ReturnType<typeof useAlerts>;
  onOpenAccount: () => void;
}) {
  const say = t(locale);
  const [problem, setProblem] = useState<TranslationKey>();
  const [busy, setBusy] = useState(false);

  if (!signedIn)
    return (
      <View style={shared.card}>
        <Text style={shared.meta}>{say("myAlertsSignIn")}</Text>
        <PrimaryButton label={say("signIn")} onPress={onOpenAccount} />
      </View>
    );

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem(undefined);
    try {
      await action();
    } catch (error) {
      const code = (error as { code?: string }).code;
      setProblem(
        code === "NO_ROADS" ? "followNoRoads" : code === "TOO_MANY_SUBSCRIPTIONS" ? "followTooMany" : "followFailed",
      );
    } finally {
      setBusy(false);
    }
  };

  const followHere = () =>
    run(async () => {
      const position = await readDeviceFix();
      if (!position.ok) return setProblem("followNoGps");
      await alerts.follow({
        name: say("followedArea", { d: new Date().toLocaleDateString() }),
        latitude: position.fix.latitude,
        longitude: position.fix.longitude,
        radius_m: 1000,
      });
    });

  return (
    <View style={{ gap: 8 }}>
      <SectionTitle eyebrow={say("accountTitle")} title={say("myAlerts")} />
      {alerts.offline && <Text style={shared.error}>{say("myAlertsOffline")}</Text>}
      {alerts.areas.map((area) => (
        <View key={area.id} style={shared.card}>
          <Text style={shared.title}>{area.name}</Text>
          <PrimaryButton
            label={say("stopFollowing")}
            onPress={() => run(() => alerts.unfollow(area.id))}
            secondary
            disabled={busy}
          />
        </View>
      ))}
      <PrimaryButton label={say("followHere")} onPress={followHere} disabled={busy} />
      {problem && <Text style={shared.error}>{say(problem)}</Text>}
      {alerts.unread > 0 && (
        <PrimaryButton label={say("markAllRead")} onPress={() => run(alerts.markAllRead)} secondary />
      )}
      {[...alerts.alerts].sort((a, b) => Number(alertInForce(b)) - Number(alertInForce(a))).map((alert) => (
        <Pressable
          key={alert.id}
          style={shared.card}
          onPress={() => !alert.read_at && run(() => alerts.markRead(alert.id))}
        >
          <Text style={shared.title}>
            {!alertInForce(alert) ? `${alert.area_alert?.label[locale] ?? (locale === "ne" ? "समाप्त" : "Ended")} · ` : !alert.read_at ? `● ${say("alertNew")} · ` : ""}
            {alert.title[locale]}
          </Text>
          <Text style={shared.meta}>{alert.body[locale]}</Text>
          <Text style={shared.meta}>{new Date(alert.created_at).toLocaleString()}</Text>
        </Pressable>
      ))}
      {alerts.alerts.length === 0 && !alerts.offline && <Text style={shared.meta}>{say("myAlertsEmpty")}</Text>}
    </View>
  );
}
