import { useMemo, useState } from "react";
import { ActivityIndicator, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { GeoMap, type MapLine } from "../components/GeoMap";
import { PrimaryButton, SectionTitle, palette } from "../components/ui";
import type { Locale } from "../i18n";
import { mapPins, type Box } from "../overview/incidents";
import { usePins } from "../overview/usePins";
import { areaLoad, busyAreas, ROAD_COLOURS, summarise, type Overview } from "../overview/model";
import { IncidentCard } from "./IncidentCard";
import { RoadCard } from "./RoadCard";
import { categoryLabel, shared, t } from "./shared";

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";

/** The first screen: the city as it is now, from `GET /overview`. */
export function HomeScreen({
  locale,
  overview,
  loading,
  failed,
  onReload,
  onPlan,
  onReport,
  signedIn,
  onAvoid,
}: {
  locale: Locale;
  overview?: Overview;
  loading: boolean;
  failed: boolean;
  onReload: () => void;
  onPlan: () => void;
  onReport: () => void;
  signedIn: boolean;
  onAvoid: (at: { lat: number; lon: number }) => void;
}) {
  const say = t(locale);
  const [picked, setPicked] = useState<{ id: string } | undefined>();
  const [view, setView] = useState<Box | null>(null);
  const [pinId, setPinId] = useState<string>();
  const [zoom, setZoom] = useState<{ box: [number, number, number, number]; key: string }>();
  const pins = usePins(view);

  const roads = overview?.roads.layer?.features;
  const lines = useMemo<MapLine[]>(
    () =>
      (roads ?? []).map((f) => ({
        id: f.properties.road_stretch_id,
        coordinates: f.geometry.coordinates,
        color: ROAD_COLOURS[f.properties.status],
        width: 5,
      })),
    [roads],
  );
  const heat = overview?.heatmap.cells;
  const pickedRoad = picked ? roads?.find((f) => f.properties.road_stretch_id === picked.id) : undefined;
  const summary = overview ? summarise(overview) : undefined;
  const areas = overview ? busyAreas(overview) : [];

  const lineFor = (n: number, key: Parameters<typeof say>[0]) => say(key, { n });
  const facts = summary
    ? [
        summary.closed > 0 && { text: lineFor(summary.closed, "nowClosed"), colour: ROAD_COLOURS.CLOSED },
        summary.likelyBlocked > 0 && { text: lineFor(summary.likelyBlocked, "nowBlocked"), colour: ROAD_COLOURS.LIKELY_BLOCKED },
        summary.caution > 0 && { text: lineFor(summary.caution, "nowCaution"), colour: ROAD_COLOURS.CAUTION },
        summary.floodRaining > 0 && { text: lineFor(summary.floodRaining, "nowFlood"), colour: ROAD_COLOURS.FLOOD_PRONE },
        summary.alerts > 0 && { text: lineFor(summary.alerts, "nowAlerts"), colour: palette.red },
      ].filter((item): item is { text: string; colour: string } => Boolean(item))
    : [];

  return (
    <ScrollView
      style={shared.page}
      contentContainerStyle={styles.content}
      refreshControl={<RefreshControl refreshing={loading && !overview} onRefresh={onReload} />}
    >
      <View style={styles.mapBox}>
        <GeoMap
          label="City overview map"
          heat={heat}
          lines={lines}
          pins={mapPins(pins)}
          fit={zoom?.box}
          fitKey={zoom?.key}
          onView={setView}
          onPinPress={(id) => {
            setPinId(id);
            setPicked(undefined);
          }}
          onHeatPress={(cellId) => {
            const cell = heat?.find((c) => c.cell_id === cellId);
            if (cell) setZoom({ box: [cell.bounds.west, cell.bounds.south, cell.bounds.east, cell.bounds.north], key: cellId + Date.now() });
          }}
          onLinePress={(id) => {
            setPicked({ id });
            setPinId(undefined);
          }}
          onPress={() => {
            setPicked(undefined);
            setPinId(undefined);
          }}
        />
        <View style={styles.legend} pointerEvents="none">
          {([
            ["CLOSED", "legendClosed"],
            ["LIKELY_BLOCKED", "legendBlocked"],
            ["CAUTION", "legendCaution"],
            ["FLOOD_PRONE", "legendFlood"],
          ] as const).map(([status, key]) => (
            <View key={status} style={styles.legendRow}>
              <View style={[styles.swatch, { backgroundColor: ROAD_COLOURS[status] }]} />
              <Text style={styles.legendText}>{say(key)}</Text>
            </View>
          ))}
          <View style={styles.legendRow}>
            <View style={[styles.swatch, { backgroundColor: "rgba(217,45,58,0.5)" }]} />
            <Text style={styles.legendText}>{say("legendHeat")}</Text>
          </View>
        </View>
      </View>

      <View style={styles.body}>
        {pinId ? (
          <IncidentCard key={pinId} locale={locale} id={pinId} signedIn={signedIn} onClose={() => setPinId(undefined)} onAvoid={onAvoid} />
        ) : pickedRoad ? (
          <RoadCard
            locale={locale}
            name={pickedRoad.properties.name}
            stretchId={pickedRoad.properties.road_stretch_id}
            status={pickedRoad.properties.status}
            onClose={() => setPicked(undefined)}
          />
        ) : (
          <Text style={shared.meta}>{say("roadTapHint")} {say("incZoomHint")}</Text>
        )}

        <View style={shared.row}>
          <View style={shared.flex}>
            <PrimaryButton label={say("homePlan")} onPress={onPlan} />
          </View>
          <View style={shared.flex}>
            <PrimaryButton label={say("homeReport")} onPress={onReport} secondary />
          </View>
        </View>

        <View style={shared.card} accessibilityLabel={say("nowTitle")}>
          <Text style={shared.title}>{say("nowTitle")}</Text>
          {loading && !overview && (
            <View style={shared.row}>
              <ActivityIndicator color={palette.teal} />
              <Text style={shared.meta}>{say("homeLoading")}</Text>
            </View>
          )}
          {failed && !overview && (
            <>
              <Text style={shared.error}>{say("homeUnavailable")}</Text>
              <PrimaryButton label={say("tryAgain")} onPress={onReload} secondary />
            </>
          )}
          {summary && summary.quiet && <Text style={shared.ok}>{say("nowQuiet")}</Text>}
          {facts.map((fact) => (
            <View key={fact.text} style={styles.fact}>
              <View style={[styles.dot, { backgroundColor: fact.colour }]} />
              <Text style={styles.factText}>{fact.text}</Text>
            </View>
          ))}
          {summary && (
            <Text style={shared.meta}>
              {summary.rain.state === "forecast-down"
                ? say("nowRainDown")
                : summary.rain.state === "warnings"
                  ? say("nowRainWarn", { n: summary.rain.places })
                  : say("nowRainClear")}
            </Text>
          )}
          {overview && <Text style={shared.meta}>{say("homeUpdated", { t: when(overview.generated_at) })}</Text>}
          {failed && overview && <Text style={shared.meta}>{say("homeUnavailable")}</Text>}
        </View>

        {overview && (
          <>
            <SectionTitle title={say("homeUpcoming")} />
            {overview.warnings.scheduled_closures.items.length === 0 ? (
              <Text style={shared.meta}>{say("homeUpcomingNone")}</Text>
            ) : (
              overview.warnings.scheduled_closures.items.map((item) => (
                <View key={item.id} style={shared.card}>
                  <Text style={shared.title}>{item.road_names.join(", ") || say("roadUnnamed")}</Text>
                  <Text style={shared.meta}>
                    {categoryLabel(locale, item.cause)} · {say("upcomingFrom", { when: when(item.starts_at) })}
                  </Text>
                </View>
              ))
            )}

            <SectionTitle title={say("homeAreas")} />
            {areas.length === 0 ? (
              <Text style={shared.meta}>{say("homeAreasNone")}</Text>
            ) : (
              areas.map((area) => (
                <View key={area.municipality?.code ?? "none"} style={shared.card}>
                  <View style={shared.row}>
                    <Text style={[shared.title, shared.flex]}>{area.municipality?.name ?? "—"}</Text>
                    <Text style={shared.meta}>{areaLoad(area)}</Text>
                  </View>
                  <Text style={shared.meta}>
                    {[
                      area.open_incidents.total > 0 && say("areaReports", { n: area.open_incidents.total }),
                      area.roads_not_ok.total > 0 && say("areaRoads", { n: area.roads_not_ok.total }),
                      area.active_warnings.official_alerts + area.active_warnings.scheduled_closures > 0 &&
                        say("areaWarnings", { n: area.active_warnings.official_alerts + area.active_warnings.scheduled_closures }),
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </Text>
                  {area.wards.slice(0, 4).map((w) => (
                    <Text key={w.ward.code} style={shared.meta}>
                      {w.ward.name} · {areaLoad(w)}
                    </Text>
                  ))}
                </View>
              ))
            )}
          </>
        )}
        <Pressable onPress={onReload} accessibilityRole="button" style={styles.refresh}>
          <Text style={styles.refreshText}>↻ {say("tryAgain")}</Text>
        </Pressable>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  content: { paddingBottom: 30 },
  mapBox: { height: 330, backgroundColor: "#dfe8e8" },
  legend: {
    position: "absolute",
    left: 10,
    top: 10,
    gap: 3,
    padding: 8,
    borderRadius: 12,
    backgroundColor: "rgba(255,255,255,0.92)",
  },
  legendRow: { flexDirection: "row", alignItems: "center", gap: 6 },
  swatch: { width: 18, height: 5, borderRadius: 3 },
  legendText: { color: palette.ink, fontSize: 12, fontWeight: "600" },
  body: { padding: 16, gap: 12 },
  fact: { flexDirection: "row", alignItems: "center", gap: 8 },
  dot: { width: 10, height: 10, borderRadius: 5 },
  factText: { color: palette.ink, fontSize: 14, fontWeight: "700" },
  refresh: { alignSelf: "center", padding: 8 },
  refreshText: { color: palette.teal, fontWeight: "700", fontSize: 13 },
});
