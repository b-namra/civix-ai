import { useMemo, useState } from "react";
import * as ImagePicker from "expo-image-picker";
import * as Location from "expo-location";
import {
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
} from "react-native";
import {
  aroundSummary,
  canOfferSaferRoute,
  heatZoneExplanation,
  verificationCopy,
} from "./domain";
import { translate, type Locale, type TranslationKey } from "./i18n";
import { submitCitizenReport } from "./api/client";
import { CivixMap } from "./components/CivixMap";
import {
  palette,
  PrimaryButton,
  SectionTitle,
  SeverityPill,
  Sheet,
  severityColor,
  VerificationBadge,
} from "./components/ui";
import type {
  CitizenIncident,
  Coordinate,
  HeatZone,
  MapMode,
  PublicAlert,
  PublicSituation,
  ReportActivity,
  SavedArea,
} from "./types";

const modeKeys: { mode: MapMode; key: TranslationKey; mark: string }[] = [
  { mode: "overall", key: "overall", mark: "◎" },
  { mode: "roads", key: "roads", mark: "═" },
  { mode: "rain", key: "rain", mark: "☂" },
  { mode: "water", key: "water", mark: "≈" },
  { mode: "hazards", key: "hazards", mark: "△" },
];
const formatAgo = (date: string) => {
  const minutes = Math.max(
    1,
    Math.floor((Date.now() - new Date(date).getTime()) / 60000),
  );
  return minutes < 60
    ? `${minutes} min ago`
    : `${Math.floor(minutes / 60)} hr ago`;
};

interface MapScreenProps {
  situation: PublicSituation;
  locale: Locale;
  selectedZone?: HeatZone;
  selectedIncident?: CitizenIncident;
  saferRoute: boolean;
  locationPermission: "checking" | "granted" | "denied";
  onLocation: (
    permission: "granted" | "denied",
    coordinate?: Coordinate,
  ) => void;
  onZone: (zone?: HeatZone) => void;
  onIncident: (incident?: CitizenIncident) => void;
  onSaferRoute: (enabled: boolean) => void;
  onReport: () => void;
}
export function MapScreen(props: MapScreenProps) {
  const {
    situation,
    locale,
    selectedZone,
    selectedIncident,
    saferRoute,
    locationPermission,
    onLocation,
    onZone,
    onIncident,
    onSaferRoute,
    onReport,
  } = props;
  const [mode, setMode] = useState<MapMode>("overall");
  const [rainFrame, setRainFrame] = useState<"NOW" | "+1H" | "+3H">("NOW");
  const [userLocation, setUserLocation] = useState<Coordinate>();
  const t = (key: TranslationKey) => translate(locale, key);
  const around = useMemo(
    () => aroundSummary(situation.incidents),
    [situation.incidents],
  );
  const requestLocation = async () => {
    const permission = await Location.requestForegroundPermissionsAsync();
    if (permission.status !== "granted") {
      onLocation("denied");
      return;
    }
    const current = await Location.getCurrentPositionAsync({
      accuracy: Location.Accuracy.Balanced,
    });
    const coordinate = {
      latitude: current.coords.latitude,
      longitude: current.coords.longitude,
    };
    setUserLocation(coordinate);
    onLocation("granted", coordinate);
  };
  return (
    <View style={styles.mapScreen}>
      <View style={styles.mapHeader}>
        <View>
          <Text style={styles.miniLabel}>{t("municipality")}</Text>
          <Pressable style={styles.placeButton} accessibilityRole="button">
            <Text style={styles.placeMark}>⌖</Text>
            <Text style={styles.placeText}>Kathmandu</Text>
            <Text style={styles.chevron}>⌄</Text>
          </Pressable>
        </View>
        <Pressable
          style={styles.searchButton}
          accessibilityLabel={t("searchPlace")}
        >
          <Text style={styles.searchIcon}>⌕</Text>
          <Text style={styles.searchText}>{t("searchPlace")}</Text>
        </Pressable>
        <View style={styles.freshChip}>
          <View style={styles.liveDot} />
          <Text>{formatAgo(situation.fetchedAt)}</Text>
        </View>
      </View>
      {situation.cached && (
        <View style={styles.offlineBanner}>
          <Text>○</Text>
          <Text>{t("cachedData")}</Text>
        </View>
      )}
      <View style={styles.modeBar}>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.modeContent}
        >
          {modeKeys.map((item) => (
            <Pressable
              key={item.mode}
              onPress={() => setMode(item.mode)}
              accessibilityRole="button"
              accessibilityState={{ selected: mode === item.mode }}
              style={[
                styles.modeButton,
                mode === item.mode && styles.modeActive,
              ]}
            >
              <Text
                style={[
                  styles.modeMark,
                  mode === item.mode && styles.modeTextActive,
                ]}
              >
                {item.mark}
              </Text>
              <Text
                style={[
                  styles.modeText,
                  mode === item.mode && styles.modeTextActive,
                ]}
              >
                {t(item.key)}
              </Text>
            </Pressable>
          ))}
        </ScrollView>
      </View>
      {mode === "rain" && (
        <View style={styles.rainControl}>
          <View>
            <Text style={styles.rainTitle}>
              {rainFrame === "NOW" ? t("observedRain") : t("forecastRain")}
            </Text>
            <Text style={styles.rainSource}>
              {rainFrame === "NOW"
                ? "Observed snapshot · 4 min ago"
                : "FORECAST · Open-Meteo · model guidance"}
            </Text>
          </View>
          <View style={styles.frameButtons}>
            {["NOW", "+1H", "+3H"].map((frame) => (
              <Pressable
                key={frame}
                onPress={() => setRainFrame(frame as typeof rainFrame)}
                style={[
                  styles.frameButton,
                  frame === rainFrame && styles.frameActive,
                ]}
              >
                <Text
                  style={
                    frame === rainFrame
                      ? styles.frameActiveText
                      : styles.frameText
                  }
                >
                  {frame}
                </Text>
              </Pressable>
            ))}
          </View>
        </View>
      )}
      <View style={styles.mapCanvas}>
        <CivixMap
          incidents={situation.incidents}
          zones={situation.zones}
          mode={mode}
          userLocation={userLocation}
          selectedZoneId={selectedZone?.id}
          saferRoute={saferRoute}
          onZonePress={onZone}
          onIncidentPress={onIncident}
        />
        <View style={styles.mapFloatRight}>
          <Pressable
            style={styles.floatingControl}
            onPress={requestLocation}
            accessibilityLabel={t("recenter")}
          >
            <Text>⌖</Text>
          </Pressable>
          <Pressable
            style={styles.floatingControl}
            accessibilityLabel={t("layers")}
          >
            <Text>▱</Text>
          </Pressable>
        </View>
        <View style={styles.legend}>
          <View
            style={[
              styles.legendDot,
              { backgroundColor: severityColor.normal },
            ]}
          />
          <Text>{t("normal")}</Text>
          <View
            style={[
              styles.legendDot,
              { backgroundColor: severityColor.elevated },
            ]}
          />
          <Text>{t("elevated")}</Text>
          <View
            style={[
              styles.legendDot,
              { backgroundColor: severityColor.significant },
            ]}
          />
          <Text>{t("significant")}</Text>
          <View
            style={[
              styles.legendDot,
              { backgroundColor: severityColor.severe },
            ]}
          />
          <Text>{t("severe")}</Text>
        </View>
      </View>
      {locationPermission === "denied" &&
        !selectedZone &&
        !selectedIncident && (
          <View style={styles.permissionCard}>
            <View>
              <Text style={styles.permissionTitle}>{t("locationDenied")}</Text>
              <Text style={styles.permissionBody}>{t("locationHelp")}</Text>
            </View>
            <PrimaryButton
              label={t("enableLocation")}
              onPress={requestLocation}
              secondary
            />
          </View>
        )}
      {!selectedZone && !selectedIncident && !saferRoute && (
        <Sheet>
          <SectionTitle
            eyebrow={t("aroundYou")}
            title={`${around.severe} severe · ${around.moderate} moderate`}
          />
          <Text style={styles.summaryCopy}>
            Conditions are concentrated around the southern road corridor. Tap
            any coloured area to understand why.
          </Text>
          {around.nearest && (
            <Pressable
              style={styles.nearestCard}
              onPress={() => onIncident(around.nearest)}
            >
              <View
                style={[
                  styles.nearestIcon,
                  {
                    backgroundColor: `${severityColor[around.nearest.severity]}18`,
                  },
                ]}
              >
                <Text style={{ color: severityColor[around.nearest.severity] }}>
                  !
                </Text>
              </View>
              <View style={styles.flex}>
                <Text style={styles.cardTitle}>{around.nearest.title}</Text>
                <Text style={styles.cardMeta}>
                  850 m · {verificationCopy(around.nearest.verification)} ·{" "}
                  {formatAgo(around.nearest.lastConfirmed)}
                </Text>
              </View>
              <Text>›</Text>
            </Pressable>
          )}
          <PrimaryButton label={t("reportIssue")} onPress={onReport} />
        </Sheet>
      )}
      {selectedZone && (
        <ZoneSheet
          zone={selectedZone}
          incidents={situation.incidents}
          t={t}
          onClose={() => onZone(undefined)}
          onIncident={(incident) => onIncident(incident)}
          onSaferRoute={() => onSaferRoute(true)}
        />
      )}
      {selectedIncident && !saferRoute && (
        <IncidentSheet
          incident={selectedIncident}
          t={t}
          onClose={() => onIncident(undefined)}
          onSaferRoute={() => onSaferRoute(true)}
        />
      )}
      {saferRoute && (
        <RouteSheet
          incident={
            selectedIncident ??
            situation.incidents.find((item) =>
              selectedZone?.incidentIds.includes(item.id),
            )
          }
          t={t}
          onClose={() => onSaferRoute(false)}
        />
      )}
    </View>
  );
}

function ZoneSheet({
  zone,
  incidents,
  t,
  onClose,
  onIncident,
  onSaferRoute,
}: {
  zone: HeatZone;
  incidents: CitizenIncident[];
  t: (key: TranslationKey) => string;
  onClose: () => void;
  onIncident: (incident: CitizenIncident) => void;
  onSaferRoute: () => void;
}) {
  const contributors = incidents.filter((item) =>
    zone.incidentIds.includes(item.id),
  );
  const routeAvailable = contributors.some(canOfferSaferRoute);
  return (
    <Sheet tall>
      <View style={styles.sheetTop}>
        <View>
          <Text style={styles.miniLabel}>{zone.name}</Text>
          <Text
            style={[styles.zoneTitle, { color: severityColor[zone.level] }]}
          >
            {zone.level.toUpperCase()} DISRUPTION
          </Text>
        </View>
        <Pressable
          accessibilityLabel="Close zone details"
          onPress={onClose}
          style={styles.close}
        >
          <Text>×</Text>
        </Pressable>
      </View>
      <Text style={styles.whyTitle}>{t("whyArea")}</Text>
      {zone.components.map((component) => (
        <View style={styles.causeRow} key={component.label}>
          <View
            style={[
              styles.causeMark,
              { backgroundColor: `${severityColor[zone.level]}18` },
            ]}
          >
            <Text style={{ color: severityColor[zone.level] }}>!</Text>
          </View>
          <View style={styles.flex}>
            <Text style={styles.cardTitle}>{component.label}</Text>
            <Text style={styles.cardMeta}>{component.explanation}</Text>
          </View>
          <Text style={styles.causeScore}>
            {Math.round(component.value * 100)}
          </Text>
        </View>
      ))}
      <View style={styles.sourceBox}>
        <Text style={styles.sourceTitle}>What this means</Text>
        {heatZoneExplanation(zone)
          .slice(0, 2)
          .map((line) => (
            <Text key={line} style={styles.sourceLine}>
              • {line}
            </Text>
          ))}
        <Text style={styles.sourceMeta}>
          Updated {formatAgo(zone.updatedAt)} · Municipality, public
          observations and observed environment data
        </Text>
      </View>
      <View style={styles.twoButtons}>
        <PrimaryButton
          label={t("viewIncidents")}
          onPress={() => contributors[0] && onIncident(contributors[0])}
          secondary
        />
        <PrimaryButton
          label={t("saferRoute")}
          onPress={onSaferRoute}
          disabled={!routeAvailable}
        />
      </View>
    </Sheet>
  );
}

function IncidentSheet({
  incident,
  t,
  onClose,
  onSaferRoute,
}: {
  incident: CitizenIncident;
  t: (key: TranslationKey) => string;
  onClose: () => void;
  onSaferRoute: () => void;
}) {
  return (
    <Sheet tall>
      <View style={styles.sheetTop}>
        <View style={styles.flex}>
          <SeverityPill severity={incident.severity} />
          <Text style={styles.incidentTitle}>{incident.title}</Text>
          <Text style={styles.locationText}>⌖ {incident.locationName}</Text>
        </View>
        <Pressable
          accessibilityLabel="Close incident details"
          onPress={onClose}
          style={styles.close}
        >
          <Text>×</Text>
        </Pressable>
      </View>
      <VerificationBadge state={incident.verification} />
      <Text style={styles.verificationCopy}>
        {verificationCopy(incident.verification)}
      </Text>
      <View style={styles.factGrid}>
        <Fact label="First seen" value={formatAgo(incident.firstSeen)} />
        <Fact
          label="Last confirmed"
          value={formatAgo(incident.lastConfirmed)}
        />
        <Fact label="Observations" value={`${incident.observationCount}`} />
        <Fact label="Municipality" value={incident.municipalityStatus} />
      </View>
      {incident.roadImpact && (
        <View style={styles.roadCard}>
          <Text style={styles.roadIcon}>═</Text>
          <View style={styles.flex}>
            <Text style={styles.cardTitle}>
              Road accessibility · {incident.roadImpact.state}
            </Text>
            <Text style={styles.cardMeta}>
              {incident.roadImpact.official ? t("official") : t("provisional")}{" "}
              · updated {formatAgo(incident.roadImpact.freshness)}
            </Text>
          </View>
        </View>
      )}
      <Text style={styles.whyTitle}>{t("evidence")}</Text>
      {incident.evidence.map((evidence, index) => (
        <View style={styles.evidenceCard} key={evidence.id}>
          <View
            style={[
              styles.evidenceThumb,
              { backgroundColor: ["#658b91", "#826f58", "#55788a"][index % 3] },
            ]}
          >
            <Text style={styles.evidenceMark}>
              {evidence.kind === "video"
                ? "▶"
                : evidence.kind === "weather"
                  ? "☂"
                  : "▧"}
            </Text>
          </View>
          <View style={styles.flex}>
            <Text style={styles.cardTitle}>{evidence.source}</Text>
            <Text style={styles.cardMeta}>
              {evidence.approximateLocation} · {formatAgo(evidence.timestamp)}
            </Text>
            <Text style={styles.corroboration}>
              {evidence.corroborations} corroboration
              {evidence.corroborations === 1 ? "" : "s"} ·{" "}
              {evidence.verification.replaceAll("_", " ")}
            </Text>
          </View>
        </View>
      ))}
      <Text style={styles.privacyNote}>
        {t("publicSources")} · {t("noAutoplay")}
      </Text>
      {canOfferSaferRoute(incident) && (
        <PrimaryButton label={t("saferRoute")} onPress={onSaferRoute} />
      )}
    </Sheet>
  );
}

function RouteSheet({
  incident,
  t,
  onClose,
}: {
  incident?: CitizenIncident;
  t: (key: TranslationKey) => string;
  onClose: () => void;
}) {
  return (
    <Sheet>
      <View style={styles.sheetTop}>
        <View>
          <Text style={styles.miniLabel}>{t("avoidRoad")}</Text>
          <Text style={styles.incidentTitle}>Safer alternative available</Text>
        </View>
        <Pressable
          accessibilityLabel="Close safer route"
          onPress={onClose}
          style={styles.close}
        >
          <Text>×</Text>
        </Pressable>
      </View>
      <View style={styles.routeStats}>
        <Fact
          label="Added time"
          value={`~${incident?.roadImpact?.addedMinutes ?? 8} min`}
        />
        <Fact
          label="Added distance"
          value={`${incident?.roadImpact?.addedKm ?? 1.4} km`}
        />
        <Fact
          label="Hazard avoided"
          value={incident?.title ?? "Affected road"}
        />
      </View>
      <View style={styles.routeStatus}>
        <Text style={styles.routeShield}>
          {incident?.roadImpact?.official ? "✓" : "?"}
        </Text>
        <View style={styles.flex}>
          <Text style={styles.cardTitle}>
            {incident?.roadImpact?.official ? t("official") : t("provisional")}
          </Text>
          <Text style={styles.cardMeta}>
            {t("routeFreshness")}:{" "}
            {incident?.roadImpact
              ? formatAgo(incident.roadImpact.freshness)
              : "just now"}
          </Text>
        </View>
      </View>
      <Text style={styles.privacyNote}>
        Civix is not a permanent navigation service. Recheck conditions before
        travel.
      </Text>
      <PrimaryButton label="Start route preview" onPress={() => undefined} />
    </Sheet>
  );
}

export function AlertsScreen({
  alerts,
  locale,
  onAlert,
}: {
  alerts: PublicAlert[];
  locale: Locale;
  onAlert: (alert: PublicAlert) => void;
}) {
  const t = (key: TranslationKey) => translate(locale, key);
  return (
    <ScrollView style={styles.page} contentContainerStyle={styles.pageContent}>
      <SectionTitle eyebrow="Geographically relevant" title={t("alerts")} />
      <Text style={styles.pageIntro}>
        Only verified severe events, route impacts and report updates near you
        or a saved area appear here.
      </Text>
      {alerts.map((alert) => (
        <Pressable
          key={alert.id}
          style={styles.alertCard}
          onPress={() => onAlert(alert)}
        >
          <View
            style={[
              styles.alertBand,
              { backgroundColor: severityColor[alert.severity] },
            ]}
          />
          <View style={styles.flex}>
            <View style={styles.alertTop}>
              <SeverityPill severity={alert.severity} />
              <Text style={styles.cardMeta}>{formatAgo(alert.issuedAt)}</Text>
            </View>
            <Text style={styles.alertTitle}>{alert.title}</Text>
            <Text style={styles.alertBody}>{alert.body}</Text>
            <Text style={styles.alertArea}>
              ⌖ {alert.area} · tap to view on map
            </Text>
          </View>
        </Pressable>
      ))}
    </ScrollView>
  );
}

export function ReportScreen({
  locale,
  onSubmitted,
  offline,
}: {
  locale: Locale;
  onSubmitted: (activity: ReportActivity) => void;
  offline: boolean;
}) {
  const t = (key: TranslationKey) => translate(locale, key);
  const [mediaUri, setMediaUri] = useState<string>();
  const [mediaMimeType, setMediaMimeType] = useState("image/jpeg");
  const [description, setDescription] = useState("");
  const [step, setStep] = useState<
    "capture" | "analysis" | "checking" | "done"
  >("capture");
  const [category, setCategory] = useState("ROAD_OBSTRUCTION");
  const [linked, setLinked] = useState(false);
  const chooseMedia = async (camera: boolean) => {
    const result = camera
      ? await ImagePicker.launchCameraAsync({
          mediaTypes: ["images", "videos"],
          quality: 0.65,
          videoMaxDuration: 15,
        })
      : await ImagePicker.launchImageLibraryAsync({
          mediaTypes: ["images", "videos"],
          quality: 0.65,
          videoMaxDuration: 15,
        });
    if (!result.canceled && result.assets[0]) {
      setMediaUri(result.assets[0].uri);
      setMediaMimeType(
        result.assets[0].mimeType ??
          (result.assets[0].type === "video" ? "video/mp4" : "image/jpeg"),
      );
    }
  };
  const submit = async () => {
    setStep("checking");
    const clientId = `citizen-${Date.now()}`;
    try {
      const result = await submitCitizenReport({
        description,
        category,
        latitude: 27.6924,
        longitude: 85.3006,
        clientId,
        media: mediaUri
          ? { uri: mediaUri, mimeType: mediaMimeType }
          : undefined,
      });
      setLinked(Boolean(result.linkedIncidentId));
      setStep("done");
      onSubmitted({
        id: result.observationId,
        title: description || category.replaceAll("_", " "),
        locationName: "Current / selected map location",
        submittedAt: new Date().toISOString(),
        status: offline ? "SUBMITTED" : "UNDER_REVIEW",
        linkedIncidentId: result.linkedIncidentId,
        strengthenedCount: result.corroborations,
      });
    } catch {
      setStep("done");
      setLinked(false);
      onSubmitted({
        id: clientId,
        title: description || category.replaceAll("_", " "),
        locationName: "Current / selected map location",
        submittedAt: new Date().toISOString(),
        status: "SUBMITTED",
      });
    }
  };
  if (step === "done")
    return (
      <ScrollView
        style={styles.page}
        contentContainerStyle={styles.pageContent}
      >
        <View style={styles.successMark}>
          <Text>✓</Text>
        </View>
        <SectionTitle
          title={
            linked
              ? "Your observation strengthened an existing incident"
              : offline
                ? t("retrying")
                : "A new incident is awaiting verification"
          }
        />
        <Text style={styles.pageIntro}>
          {linked
            ? "It was linked to an incident supported by 5 other observations. Duplicate evidence improves confidence and freshness."
            : "You can follow each review and response step in Activity."}
        </Text>
        <PrimaryButton label="View report activity" onPress={() => undefined} />
      </ScrollView>
    );
  if (step === "checking")
    return (
      <View style={styles.centerPage}>
        <Text style={styles.checkingMark}>◎</Text>
        <Text style={styles.checkingTitle}>
          Checking whether this is already known…
        </Text>
        <Text style={styles.pageIntro}>
          Your media is compressed and queued safely. This may continue on a
          slower connection.
        </Text>
      </View>
    );
  if (step === "analysis")
    return (
      <ScrollView
        style={styles.page}
        contentContainerStyle={styles.pageContent}
      >
        <SectionTitle
          eyebrow="Simple confirmation"
          title="Civix reviewed your report"
        />
        <View style={styles.analysisCard}>
          <Text style={styles.miniLabel}>Civix thinks this is</Text>
          <Text style={styles.analysisTitle}>
            {category.replaceAll("_", " ")}
          </Text>
          <View style={styles.factGrid}>
            <Fact label="Confidence" value="High" />
            <Fact label="Estimated severity" value="High" />
            <Fact label="Location" value="Teku" />
          </View>
          <Text style={styles.analysisNote}>
            This is an AI suggestion, not municipal verification. Your
            correction is retained separately.
          </Text>
        </View>
        <Text style={styles.whyTitle}>Is this correct?</Text>
        <View style={styles.categoryGrid}>
          {["ROAD_OBSTRUCTION", "WATERLOGGING", "FLOOD", "ROAD_DAMAGE"].map(
            (item) => (
              <Pressable
                key={item}
                onPress={() => setCategory(item)}
                style={[
                  styles.categoryButton,
                  item === category && styles.categoryActive,
                ]}
              >
                <Text
                  style={
                    item === category
                      ? styles.categoryActiveText
                      : styles.categoryText
                  }
                >
                  {item.replaceAll("_", " ")}
                </Text>
              </Pressable>
            ),
          )}
        </View>
        <View style={styles.twoButtons}>
          <PrimaryButton
            label={t("correct")}
            onPress={() => setStep("capture")}
            secondary
          />
          <PrimaryButton label={t("confirm")} onPress={submit} />
        </View>
      </ScrollView>
    );
  return (
    <ScrollView style={styles.page} contentContainerStyle={styles.pageContent}>
      <SectionTitle eyebrow="Minimal typing" title={t("reportIssue")} />
      <Text style={styles.pageIntro}>
        Capture what you can see. Civix attaches time and location, then checks
        whether the issue is already known.
      </Text>
      <View style={styles.captureBox}>
        {mediaUri ? (
          <Image
            source={{ uri: mediaUri }}
            style={styles.captureImage}
            resizeMode="cover"
          />
        ) : (
          <>
            <Text style={styles.captureMark}>▧</Text>
            <Text style={styles.captureTitle}>Photo or short video</Text>
            <Text style={styles.cardMeta}>
              Images are compressed. Videos are limited to 15 seconds.
            </Text>
          </>
        )}
      </View>
      <View style={styles.twoButtons}>
        <PrimaryButton
          label={t("takePhoto")}
          onPress={() => chooseMedia(true)}
        />
        <PrimaryButton
          label={t("chooseMedia")}
          onPress={() => chooseMedia(false)}
          secondary
        />
      </View>
      <Text style={styles.inputLabel}>Optional short description</Text>
      <TextInput
        value={description}
        onChangeText={setDescription}
        placeholder="What can you see?"
        placeholderTextColor="#839197"
        multiline
        maxLength={320}
        style={styles.descriptionInput}
      />
      <View style={styles.locationCard}>
        <Text style={styles.locationMark}>⌖</Text>
        <View style={styles.flex}>
          <Text style={styles.cardTitle}>Location and timestamp ready</Text>
          <Text style={styles.cardMeta}>
            You can correct the map point before final submission.
          </Text>
        </View>
      </View>
      <PrimaryButton
        label={t("continue")}
        onPress={() => setStep("analysis")}
        disabled={!mediaUri && description.trim().length < 4}
      />
    </ScrollView>
  );
}

export function ActivityScreen({
  activities,
  locale,
}: {
  activities: ReportActivity[];
  locale: Locale;
}) {
  const t = (key: TranslationKey) => translate(locale, key);
  return (
    <ScrollView style={styles.page} contentContainerStyle={styles.pageContent}>
      <SectionTitle eyebrow={t("reportStatus")} title={t("myReports")} />
      <Text style={styles.pageIntro}>
        Your contribution remains useful when it strengthens something already
        known.
      </Text>
      {activities.map((activity) => (
        <View key={activity.id} style={styles.activityCard}>
          <View style={styles.activityLine}>
            <View
              style={[
                styles.activityDot,
                {
                  backgroundColor:
                    activity.status === "RESOLVED"
                      ? palette.green
                      : palette.teal,
                },
              ]}
            />
            <View style={styles.flex}>
              <Text style={styles.cardTitle}>{activity.title}</Text>
              <Text style={styles.cardMeta}>
                {activity.locationName} · {formatAgo(activity.submittedAt)}
              </Text>
            </View>
            <Text style={styles.activityStatus}>
              {activity.status.replaceAll("_", " ")}
            </Text>
          </View>
          {activity.strengthenedCount && (
            <Text style={styles.strengthened}>
              Your observation strengthened an incident supported by{" "}
              {activity.strengthenedCount} observations.
            </Text>
          )}
          <View style={styles.lifecycle}>
            {[
              "SUBMITTED",
              "AI ANALYZED",
              "UNDER REVIEW",
              activity.status === "RESOLVED" ? "RESOLVED" : "VERIFIED",
            ].map((item, index) => (
              <View key={item} style={styles.lifeStep}>
                <View style={[styles.lifeDot, index < 3 && styles.lifeDone]} />
                <Text>{item}</Text>
              </View>
            ))}
          </View>
          {activity.status === "RESOLVED" && (
            <View style={styles.verifyRequest}>
              <Text style={styles.cardTitle}>
                Municipality marked this resolved. Can you confirm?
              </Text>
              <View style={styles.threeButtons}>
                {[t("fixed"), t("stillExists"), t("notChecked")].map((item) => (
                  <Pressable key={item}>
                    <Text>{item}</Text>
                  </Pressable>
                ))}
              </View>
            </View>
          )}
        </View>
      ))}
    </ScrollView>
  );
}

export function ProfileScreen({
  locale,
  onLocale,
  savedAreas,
  onSave,
  lowBandwidth,
  onLowBandwidth,
  locationDenied,
}: {
  locale: Locale;
  onLocale: (locale: Locale) => void;
  savedAreas: SavedArea[];
  onSave: (area: SavedArea) => void;
  lowBandwidth: boolean;
  onLowBandwidth: (enabled: boolean) => void;
  locationDenied: boolean;
}) {
  const t = (key: TranslationKey) => translate(locale, key);
  return (
    <ScrollView style={styles.page} contentContainerStyle={styles.pageContent}>
      <SectionTitle eyebrow="Preferences" title={t("profile")} />
      <View style={styles.profileCard}>
        <Text style={styles.settingTitle}>Language</Text>
        <View style={styles.segment}>
          {(["en", "ne"] as const).map((item) => (
            <Pressable
              key={item}
              onPress={() => onLocale(item)}
              style={[
                styles.segmentButton,
                locale === item && styles.segmentActive,
              ]}
            >
              <Text
                style={
                  locale === item
                    ? styles.segmentActiveText
                    : styles.segmentText
                }
              >
                {item === "en" ? "English" : "नेपाली"}
              </Text>
            </Pressable>
          ))}
        </View>
      </View>
      <View style={styles.profileCard}>
        <View style={styles.settingRow}>
          <View style={styles.flex}>
            <Text style={styles.settingTitle}>{t("lowBandwidth")}</Text>
            <Text style={styles.cardMeta}>
              Smaller media, cached public data and resilient uploads.
            </Text>
          </View>
          <Switch
            value={lowBandwidth}
            onValueChange={onLowBandwidth}
            trackColor={{ true: palette.tealPale }}
            thumbColor={lowBandwidth ? palette.teal : "#aab7b9"}
          />
        </View>
      </View>
      {locationDenied && (
        <View style={styles.locationFallback}>
          <Text style={styles.settingTitle}>{t("locationDenied")}</Text>
          <Text style={styles.cardMeta}>{t("locationHelp")}</Text>
        </View>
      )}
      <SectionTitle eyebrow="Relevant alerts" title={t("savedAreas")} />
      {savedAreas.map((area) => (
        <View style={styles.savedArea} key={area.id}>
          <Text style={styles.savedMark}>
            {area.label === "Home" ? "⌂" : "⌖"}
          </Text>
          <View style={styles.flex}>
            <Text style={styles.cardTitle}>{area.label}</Text>
            <Text style={styles.cardMeta}>
              {area.name} · within {area.radiusM / 1000} km
            </Text>
          </View>
          <Switch value />
        </View>
      ))}
      <PrimaryButton
        label="Add University"
        onPress={() =>
          onSave({
            id: "university",
            label: "University",
            name: "Kirtipur",
            coordinate: { latitude: 27.68, longitude: 85.29 },
            radiusM: 2000,
          })
        }
        secondary
      />
      <Text style={styles.privacyBlock}>
        Civix never displays your name, phone, email or exact contributor
        identity publicly. Public evidence uses privacy-redacted media and
        approximate locations.
      </Text>
    </ScrollView>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.fact}>
      <Text style={styles.factLabel}>{label}</Text>
      <Text style={styles.factValue}>{value}</Text>
    </View>
  );
}
const styles = StyleSheet.create({
  mapScreen: { flex: 1, backgroundColor: palette.wash },
  mapHeader: {
    minHeight: 66,
    flexDirection: "row",
    alignItems: "center",
    gap: 8,
    paddingHorizontal: 14,
    paddingVertical: 8,
    backgroundColor: palette.surface,
    borderBottomWidth: 1,
    borderBottomColor: palette.line,
    zIndex: 6,
  },
  miniLabel: {
    color: palette.muted,
    fontSize: 9,
    fontWeight: "700",
    letterSpacing: 0.7,
    textTransform: "uppercase",
  },
  placeButton: {
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    minHeight: 30,
  },
  placeMark: { color: palette.teal, fontSize: 17 },
  placeText: { color: palette.ink, fontSize: 15, fontWeight: "800" },
  chevron: { color: palette.muted },
  searchButton: {
    minWidth: 80,
    flex: 1,
    minHeight: 40,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 10,
    borderRadius: 12,
    backgroundColor: palette.wash,
  },
  searchIcon: { color: palette.muted, fontSize: 20 },
  searchText: { color: palette.muted, fontSize: 12 },
  freshChip: { flexDirection: "row", alignItems: "center", gap: 4 },
  liveDot: {
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: palette.green,
  },
  offlineBanner: {
    minHeight: 32,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 6,
    backgroundColor: "#fff2d9",
  },
  modeBar: {
    backgroundColor: palette.surface,
    borderBottomWidth: 1,
    borderBottomColor: palette.line,
    zIndex: 5,
  },
  modeContent: { gap: 6, paddingHorizontal: 12, paddingVertical: 8 },
  modeButton: {
    minHeight: 38,
    flexDirection: "row",
    alignItems: "center",
    gap: 6,
    paddingHorizontal: 11,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: palette.line,
    backgroundColor: palette.surface,
  },
  modeActive: { borderColor: palette.teal, backgroundColor: palette.tealPale },
  modeMark: { color: palette.muted, fontSize: 15 },
  modeText: { color: palette.muted, fontSize: 11, fontWeight: "700" },
  modeTextActive: { color: palette.teal },
  rainControl: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
    padding: 9,
    backgroundColor: "#eaf2f8",
    zIndex: 5,
  },
  rainTitle: { color: "#285a72", fontSize: 11, fontWeight: "800" },
  rainSource: { marginTop: 2, color: "#5e7884", fontSize: 8 },
  frameButtons: { flexDirection: "row", gap: 3 },
  frameButton: {
    minHeight: 30,
    justifyContent: "center",
    paddingHorizontal: 9,
    borderRadius: 8,
  },
  frameActive: { backgroundColor: "#315f78" },
  frameText: { color: "#5a747e", fontSize: 9, fontWeight: "700" },
  frameActiveText: { color: "#fff", fontSize: 9, fontWeight: "800" },
  mapCanvas: { flex: 1, minHeight: 300, position: "relative" },
  mapFloatRight: { position: "absolute", top: 14, right: 12, gap: 7 },
  floatingControl: {
    width: 44,
    height: 44,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 14,
    backgroundColor: palette.surface,
    shadowColor: "#17333e",
    shadowOpacity: 0.17,
    shadowRadius: 8,
    elevation: 6,
  },
  legend: {
    position: "absolute",
    left: 12,
    right: 12,
    bottom: 12,
    minHeight: 34,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
    gap: 5,
    paddingHorizontal: 8,
    borderRadius: 11,
    backgroundColor: "#fffffff2",
  },
  legendDot: { width: 7, height: 7, borderRadius: 4 },
  permissionCard: {
    position: "absolute",
    left: 12,
    right: 12,
    top: 168,
    zIndex: 20,
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    padding: 12,
    borderRadius: 14,
    backgroundColor: palette.surface,
    shadowColor: "#17333e",
    shadowOpacity: 0.15,
    shadowRadius: 10,
    elevation: 8,
  },
  permissionTitle: { color: palette.ink, fontSize: 12, fontWeight: "800" },
  permissionBody: {
    maxWidth: 220,
    marginTop: 3,
    color: palette.muted,
    fontSize: 9,
    lineHeight: 13,
  },
  summaryCopy: {
    marginBottom: 12,
    color: palette.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  nearestCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    marginBottom: 13,
    padding: 11,
    borderRadius: 13,
    backgroundColor: palette.wash,
  },
  nearestIcon: {
    width: 38,
    height: 38,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 12,
  },
  flex: { flex: 1 },
  cardTitle: { color: palette.ink, fontSize: 12, fontWeight: "700" },
  cardMeta: { marginTop: 3, color: palette.muted, fontSize: 9, lineHeight: 13 },
  sheetTop: {
    flexDirection: "row",
    alignItems: "flex-start",
    justifyContent: "space-between",
    gap: 10,
    marginBottom: 12,
  },
  close: {
    width: 34,
    height: 34,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 12,
    backgroundColor: palette.wash,
  },
  zoneTitle: {
    marginTop: 4,
    fontSize: 20,
    fontWeight: "800",
    letterSpacing: -0.3,
  },
  whyTitle: {
    marginTop: 8,
    marginBottom: 9,
    color: palette.ink,
    fontSize: 11,
    fontWeight: "800",
    letterSpacing: 0.6,
    textTransform: "uppercase",
  },
  causeRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 9,
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: palette.line,
  },
  causeMark: {
    width: 32,
    height: 32,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 10,
  },
  causeScore: { color: palette.orange, fontSize: 12, fontWeight: "800" },
  sourceBox: {
    marginVertical: 12,
    padding: 12,
    borderRadius: 13,
    backgroundColor: "#eef5f4",
  },
  sourceTitle: { color: palette.ink, fontSize: 11, fontWeight: "800" },
  sourceLine: {
    marginTop: 5,
    color: palette.muted,
    fontSize: 10,
    lineHeight: 15,
  },
  sourceMeta: { marginTop: 8, color: palette.muted, fontSize: 8 },
  twoButtons: { flexDirection: "row", gap: 8 },
  incidentTitle: {
    marginTop: 8,
    color: palette.ink,
    fontSize: 22,
    fontWeight: "800",
    letterSpacing: -0.4,
  },
  locationText: { marginTop: 4, color: palette.muted, fontSize: 11 },
  verificationCopy: {
    marginTop: 7,
    color: palette.muted,
    fontSize: 10,
    lineHeight: 15,
  },
  factGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 7,
    marginVertical: 13,
  },
  fact: {
    minWidth: "46%",
    flex: 1,
    padding: 10,
    borderRadius: 11,
    backgroundColor: palette.wash,
  },
  factLabel: { color: palette.muted, fontSize: 8, textTransform: "uppercase" },
  factValue: {
    marginTop: 4,
    color: palette.ink,
    fontSize: 11,
    fontWeight: "700",
  },
  roadCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: 9,
    padding: 11,
    borderRadius: 13,
    backgroundColor: "#fff1e3",
  },
  roadIcon: { color: palette.orange, fontSize: 18 },
  evidenceCard: {
    flexDirection: "row",
    gap: 10,
    paddingVertical: 8,
    borderBottomWidth: 1,
    borderBottomColor: palette.line,
  },
  evidenceThumb: {
    width: 64,
    height: 54,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 10,
  },
  evidenceMark: { color: "#fff", fontSize: 20 },
  corroboration: {
    marginTop: 4,
    color: palette.teal,
    fontSize: 8,
    fontWeight: "700",
  },
  privacyNote: {
    marginVertical: 11,
    color: palette.muted,
    fontSize: 9,
    lineHeight: 14,
  },
  routeStats: { flexDirection: "row", gap: 7 },
  routeStatus: {
    flexDirection: "row",
    alignItems: "center",
    gap: 9,
    marginVertical: 12,
    padding: 11,
    borderRadius: 12,
    backgroundColor: palette.tealPale,
  },
  routeShield: {
    width: 30,
    height: 30,
    color: palette.teal,
    fontSize: 20,
    fontWeight: "800",
    textAlign: "center",
  },
  page: { flex: 1, backgroundColor: "#f6f8f7" },
  pageContent: { padding: 18, paddingBottom: 38 },
  pageIntro: {
    marginTop: -4,
    marginBottom: 18,
    color: palette.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  alertCard: {
    minHeight: 145,
    flexDirection: "row",
    marginBottom: 12,
    overflow: "hidden",
    borderRadius: 16,
    backgroundColor: palette.surface,
    shadowColor: "#18343e",
    shadowOpacity: 0.06,
    shadowRadius: 8,
    elevation: 2,
  },
  alertBand: { width: 5 },
  alertTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingTop: 14,
    paddingRight: 14,
  },
  alertTitle: {
    marginTop: 10,
    color: palette.ink,
    fontSize: 16,
    fontWeight: "800",
  },
  alertBody: {
    marginTop: 6,
    paddingRight: 15,
    color: palette.muted,
    fontSize: 11,
    lineHeight: 16,
  },
  alertArea: {
    marginTop: 10,
    color: palette.teal,
    fontSize: 9,
    fontWeight: "700",
  },
  captureBox: {
    height: 220,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 10,
    overflow: "hidden",
    borderRadius: 18,
    borderWidth: 1,
    borderColor: "#cbd7d7",
    borderStyle: "dashed",
    backgroundColor: "#edf3f2",
  },
  captureImage: { width: "100%", height: "100%" },
  captureMark: { color: palette.teal, fontSize: 35 },
  captureTitle: {
    marginTop: 10,
    color: palette.ink,
    fontSize: 14,
    fontWeight: "800",
  },
  inputLabel: {
    marginTop: 19,
    marginBottom: 7,
    color: palette.ink,
    fontSize: 11,
    fontWeight: "700",
  },
  descriptionInput: {
    minHeight: 90,
    padding: 12,
    borderWidth: 1,
    borderColor: palette.line,
    borderRadius: 14,
    backgroundColor: palette.surface,
    color: palette.ink,
    textAlignVertical: "top",
  },
  locationCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: 9,
    marginVertical: 12,
    padding: 11,
    borderRadius: 13,
    backgroundColor: palette.tealPale,
  },
  locationMark: { color: palette.teal, fontSize: 20 },
  analysisCard: {
    padding: 16,
    borderRadius: 17,
    backgroundColor: palette.surface,
  },
  analysisTitle: {
    marginTop: 7,
    color: palette.teal,
    fontSize: 24,
    fontWeight: "800",
  },
  analysisNote: { color: palette.muted, fontSize: 9, lineHeight: 14 },
  categoryGrid: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 7,
    marginBottom: 14,
  },
  categoryButton: {
    minHeight: 38,
    justifyContent: "center",
    paddingHorizontal: 10,
    borderWidth: 1,
    borderColor: palette.line,
    borderRadius: 10,
    backgroundColor: palette.surface,
  },
  categoryActive: {
    borderColor: palette.teal,
    backgroundColor: palette.tealPale,
  },
  categoryText: { color: palette.muted, fontSize: 9, fontWeight: "700" },
  categoryActiveText: { color: palette.teal, fontSize: 9, fontWeight: "800" },
  centerPage: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: 32,
    backgroundColor: palette.wash,
  },
  checkingMark: { color: palette.teal, fontSize: 48 },
  checkingTitle: {
    marginTop: 15,
    color: palette.ink,
    fontSize: 20,
    fontWeight: "800",
    textAlign: "center",
  },
  successMark: {
    width: 68,
    height: 68,
    alignItems: "center",
    justifyContent: "center",
    marginBottom: 18,
    borderRadius: 34,
    backgroundColor: palette.tealPale,
  },
  activityCard: {
    marginBottom: 12,
    padding: 14,
    borderRadius: 16,
    backgroundColor: palette.surface,
  },
  activityLine: { flexDirection: "row", alignItems: "center", gap: 8 },
  activityDot: { width: 10, height: 10, borderRadius: 5 },
  activityStatus: { color: palette.teal, fontSize: 8, fontWeight: "800" },
  strengthened: {
    marginTop: 10,
    padding: 9,
    borderRadius: 9,
    color: "#48626b",
    backgroundColor: palette.wash,
    fontSize: 9,
    lineHeight: 14,
  },
  lifecycle: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginTop: 14,
    paddingTop: 12,
    borderTopWidth: 1,
    borderTopColor: palette.line,
  },
  lifeStep: { maxWidth: "24%", alignItems: "center", gap: 4 },
  lifeDot: { width: 8, height: 8, borderRadius: 4, backgroundColor: "#cbd4d5" },
  lifeDone: { backgroundColor: palette.teal },
  verifyRequest: {
    marginTop: 12,
    padding: 11,
    borderRadius: 12,
    backgroundColor: "#edf3f2",
  },
  threeButtons: { flexDirection: "row", gap: 5, marginTop: 9 },
  profileCard: {
    marginBottom: 12,
    padding: 14,
    borderRadius: 16,
    backgroundColor: palette.surface,
  },
  settingTitle: { color: palette.ink, fontSize: 13, fontWeight: "800" },
  segment: {
    flexDirection: "row",
    marginTop: 10,
    padding: 3,
    borderRadius: 11,
    backgroundColor: palette.wash,
  },
  segmentButton: {
    flex: 1,
    minHeight: 38,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 9,
  },
  segmentActive: { backgroundColor: palette.surface },
  segmentText: { color: palette.muted, fontSize: 11 },
  segmentActiveText: { color: palette.teal, fontSize: 11, fontWeight: "800" },
  settingRow: { flexDirection: "row", alignItems: "center", gap: 10 },
  locationFallback: {
    marginBottom: 18,
    padding: 13,
    borderRadius: 14,
    backgroundColor: "#fff2d8",
  },
  savedArea: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    marginBottom: 8,
    padding: 13,
    borderRadius: 14,
    backgroundColor: palette.surface,
  },
  savedMark: {
    width: 32,
    color: palette.teal,
    fontSize: 22,
    textAlign: "center",
  },
  privacyBlock: {
    marginTop: 18,
    padding: 14,
    borderRadius: 14,
    color: palette.muted,
    backgroundColor: palette.tealPale,
    fontSize: 10,
    lineHeight: 16,
  },
});
