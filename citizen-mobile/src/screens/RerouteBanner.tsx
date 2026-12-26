import { useState } from "react";
import { StyleSheet, Text, View } from "react-native";
import { PrimaryButton, palette } from "../components/ui";
import type { Locale } from "../i18n";
import type { Proposal } from "../routing/api";
import { formatClock, formatMin } from "../routing/model";
import { shared, t } from "./shared";

/** Shown when the server finds a problem on the road still ahead: accept the new route or keep yours. */
export function RerouteBanner({
  locale,
  proposal,
  onAccept,
  onKeep,
}: {
  locale: Locale;
  proposal: Proposal;
  onAccept: (id: string) => Promise<unknown>;
  onKeep: (id: string) => Promise<unknown>;
}) {
  const say = t(locale);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(false);
  const act = async (fn: (id: string) => Promise<unknown>) => {
    setBusy(true);
    setProblem(false);
    try {
      await fn(proposal.id);
    } catch {
      setProblem(true);
    } finally {
      setBusy(false);
    }
  };
  const title =
    proposal.kind === "BLOCKED_AHEAD" ? "rerouteBlocked" : proposal.kind === "FASTER_ROUTE" ? "rerouteFaster" : "rerouteNone";
  const saving = proposal.saving_s;
  return (
    <View style={styles.box} accessibilityRole="alert" accessibilityLabel="Route warning">
      <Text style={styles.title}>⚠ {say(title)}</Text>
      <Text style={styles.text}>{proposal.message}</Text>
      {proposal.blockage && (
        <Text style={shared.meta}>
          {proposal.blockage.road}
          {proposal.blockage.expected_end_at ? ` · ${formatClock(proposal.blockage.expected_end_at)}` : ""}
        </Text>
      )}
      {proposal.new_eta && (
        <Text style={styles.text}>
          {formatClock(proposal.old_eta)} → {formatClock(proposal.new_eta)}
          {saving !== null && saving > 0 ? ` (${say("rerouteSooner", { m: formatMin(saving) })})` : ""}
          {saving !== null && saving < 0 ? ` (${say("rerouteLater", { m: formatMin(-saving) })})` : ""}
        </Text>
      )}
      {proposal.retry_after && <Text style={shared.meta}>{say("rerouteRetry", { t: formatClock(proposal.retry_after) })}</Text>}
      <View style={shared.row}>
        {proposal.route && (
          <View style={shared.flex}>
            <PrimaryButton label={say("rerouteAccept")} onPress={() => act(onAccept)} disabled={busy} />
          </View>
        )}
        <View style={shared.flex}>
          <PrimaryButton
            label={say(proposal.kind === "FASTER_ROUTE" ? "rerouteKeep" : "rerouteKeepAnyway")}
            onPress={() => act(onKeep)}
            disabled={busy}
            secondary
          />
        </View>
      </View>
      {problem && <Text style={shared.error}>{say("rerouteFailed")}</Text>}
    </View>
  );
}
const styles = StyleSheet.create({
  box: { backgroundColor: "#fff4dc", borderColor: palette.amber, borderWidth: 1, borderRadius: 16, padding: 14, gap: 8 },
  title: { color: "#5c3a00", fontSize: 16, fontWeight: "800" },
  text: { color: "#3a2a00", fontSize: 14 },
});
