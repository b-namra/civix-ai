import { inLocale } from "../report/queue";
import { PhotoAiCard } from "./PhotoAiCard";
import { useState } from "react";
import { Image, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { PrimaryButton, SectionTitle, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import type { QueuedReport } from "../report/queue";
import {
  PROGRESS,
  canAnswer,
  daysLeft,
  progressIndex,
  stageOf,
  type MyReport,
  type Stage,
} from "../report/status";
import type { Answer } from "../report/transport";
import { RoadStatusLine, SignInPrompt, categoryLabel, shared, t } from "./shared";

const stageWords: Record<Stage, TranslationKey> = {
  received: "stReceived",
  review: "stReview",
  verified: "stVerified",
  assigned: "stAssigned",
  in_progress: "stInProgress",
  fixed: "stFixed",
  confirmed: "stConfirmed",
  reopened: "stReopened",
  closed: "stClosed",
};

const queueWords: Record<QueuedReport["state"], TranslationKey> = {
  waiting: "qWaiting",
  sending: "qSending",
  needs_sign_in: "qNeedsSignIn",
  rejected: "qRejected",
};

export function MyReportsScreen({
  locale,
  signedIn,
  demo,
  queued,
  mine,
  error,
  loading,
  onRefresh,
  onRetry,
  onDiscard,
  onAnswer,
  onOpenAccount,
}: {
  locale: Locale;
  signedIn: boolean;
  demo: boolean;
  queued: QueuedReport[];
  mine: MyReport[];
  error: "offline" | "sign_in" | null;
  loading: boolean;
  onRefresh: () => void;
  onRetry: (clientId: string) => void;
  onDiscard: (clientId: string) => void;
  onAnswer: (incidentId: string, answer: Answer) => Promise<void>;
  onOpenAccount: () => void;
}) {
  const say = t(locale);
  const empty = queued.length === 0 && mine.length === 0;
  return (
    <ScrollView
      style={shared.page}
      contentContainerStyle={shared.content}
      refreshControl={<RefreshControl refreshing={loading} onRefresh={onRefresh} />}
    >
      <SectionTitle eyebrow={say("reportStatus")} title={say("myReports")} />
      <Text style={shared.intro}>{say("myReportsIntro")}</Text>
      {demo && <Text style={shared.error}>{say("demoBanner")}</Text>}
      {!signedIn && !demo && <SignInPrompt locale={locale} onPress={onOpenAccount} />}
      {error === "offline" && <Text style={shared.error}>{say("cantReach")}</Text>}
      {error === "sign_in" && signedIn && <Text style={shared.error}>{say("signInToSee")}</Text>}

      {queued.map((item) => (
        <View key={item.clientId} style={shared.card}>
          <Text style={shared.title}>{categoryLabel(locale, item.category)}</Text>
          <Text style={shared.meta}>{say("qNotSent")}</Text>
          <Text style={item.state === "rejected" ? shared.error : shared.meta}>
            {say(queueWords[item.state])}
            {item.state === "needs_sign_in" ? ` — ${say("signInToSend")}` : ""}
          </Text>
          {item.lastError && (
            <Text style={shared.meta}>
              {say("qLastProblem")}: {inLocale(item.lastError, locale)}
            </Text>
          )}
          <View style={shared.row}>
            {item.state !== "rejected" && item.state !== "needs_sign_in" && (
              <View style={shared.flex}>
                <PrimaryButton label={say("qSendNow")} onPress={() => onRetry(item.clientId)} />
              </View>
            )}
            {item.state === "needs_sign_in" && (
              <View style={shared.flex}>
                <PrimaryButton label={say("signIn")} onPress={onOpenAccount} />
              </View>
            )}
            <View style={shared.flex}>
              <PrimaryButton label={say("qDelete")} onPress={() => onDiscard(item.clientId)} secondary />
            </View>
          </View>
        </View>
      ))}

      {mine.map((report) => (
        <ReportCard key={report.observationId} locale={locale} report={report} onAnswer={onAnswer} />
      ))}

      {empty && !error && <Text style={shared.intro}>{say("myReportsEmpty")}</Text>}
    </ScrollView>
  );
}

function ReportCard({
  locale,
  report,
  onAnswer,
}: {
  locale: Locale;
  report: MyReport;
  onAnswer: (incidentId: string, answer: Answer) => Promise<void>;
}) {
  const say = t(locale);
  const stage = stageOf(report);
  const index = progressIndex(stage);
  const [message, setMessage] = useState<string>();
  // Remember which link failed: a refresh brings a new signed link, which gets a new try.
  const [failedUrl, setFailedUrl] = useState<string>();
  const incident = report.incident;
  const photoFailed = failedUrl === incident?.resolution?.afterPhotoUrl;
  const open = canAnswer(report);
  const left = daysLeft(report);

  const reply = async (answer: Answer) => {
    try {
      await onAnswer(incident!.id, answer);
      setMessage(say("answerSent"));
    } catch {
      setMessage(say("answerFailed"));
    }
  };

  return (
    <View style={shared.card}>
      <View style={shared.row}>
        <View style={shared.flex}>
          <Text style={shared.title}>{categoryLabel(locale, report.category)}</Text>
          {report.description ? <Text style={shared.meta}>{report.description}</Text> : null}
          <Text style={shared.meta}>
            {say("reportedAt")} {report.observedAt ? new Date(report.observedAt).toLocaleString() : ""}
          </Text>
        </View>
        <Text style={[styles.stage, stage === "reopened" && { color: palette.red }]}>
          {say(stageWords[stage])}
        </Text>
      </View>

      <View style={styles.line}>
        {PROGRESS.map((step, position) => (
          <View
            key={step}
            style={[styles.dot, index >= 0 && position <= index ? styles.dotOn : styles.dotOff]}
          />
        ))}
      </View>

      {report.photoAi && <PhotoAiCard locale={locale} ai={report.photoAi} />}
      {report.roadStatus && <RoadStatusLine locale={locale} status={report.roadStatus} />}

      {incident?.resolution && (
        <View style={styles.resolution}>
          {incident.resolution.afterPhotoRecorded && (
            <Text style={shared.ok}>✓ {say("afterPhotoRecorded")}</Text>
          )}
          {incident.resolution.afterPhotoUrl && !photoFailed && (
            <Image
              source={{ uri: incident.resolution.afterPhotoUrl }}
              style={styles.afterPhoto}
              resizeMode="cover"
              accessibilityLabel={say("afterPhotoTitle")}
              onError={() => setFailedUrl(incident.resolution!.afterPhotoUrl!)}
            />
          )}
          {incident.resolution.afterPhotoUrl && photoFailed && (
            <Text style={shared.meta}>{say("afterPhotoExpired")}</Text>
          )}
          {incident.resolution.note ? (
            <Text style={shared.meta}>
              {say("municipalityNote")}: {incident.resolution.note}
            </Text>
          ) : null}
        </View>
      )}

      {open && (
        <View style={styles.ask}>
          <Text style={shared.title}>{say("fixedQuestion")}</Text>
          <Text style={shared.meta}>
            {left === 0 ? say("answerByToday") : say("answerBy", { d: left ?? 7 })}
          </Text>
          <View style={shared.row}>
            <View style={shared.flex}>
              <PrimaryButton label={say("confirmFixed")} onPress={() => reply("CONFIRMED")} />
            </View>
            <View style={shared.flex}>
              <PrimaryButton label={say("notFixedBtn")} onPress={() => reply("NOT_FIXED")} secondary />
            </View>
          </View>
        </View>
      )}
      {stage === "fixed" && !open && <Text style={shared.meta}>{say("windowClosed")}</Text>}
      {stage === "reopened" && <Text style={shared.meta}>{say("reopenedNote")}</Text>}
      {message && <Text style={shared.ok}>{message}</Text>}
    </View>
  );
}

const styles = StyleSheet.create({
  stage: { color: palette.teal, fontWeight: "800", fontSize: 12, maxWidth: 120, textAlign: "right" },
  line: { flexDirection: "row", gap: 4 },
  dot: { flex: 1, height: 5, borderRadius: 3 },
  dotOn: { backgroundColor: palette.teal },
  dotOff: { backgroundColor: palette.line },
  afterPhoto: { width: "100%", height: 170, borderRadius: 10, backgroundColor: palette.line },
  resolution: { gap: 3, backgroundColor: palette.wash, borderRadius: 10, padding: 8 },
  ask: { gap: 6, borderTopWidth: 1, borderTopColor: palette.line, paddingTop: 8 },
});
