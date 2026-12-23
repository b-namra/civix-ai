import { useCallback, useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, TextInput, View } from "react-native";
import { GeoMap, type MapLine, type MapPin } from "../components/GeoMap";
import { PrimaryButton, palette } from "../components/ui";
import type { Locale, TranslationKey } from "../i18n";
import { ROAD_COLOURS, type Overview } from "../overview/model";
import { readDeviceFix, readFixIfAllowed } from "../report/deviceLocation";
import { nearestPlace, planRoute, type LiveRoute, type Stop, type Vehicle } from "../routing/api";
import {
  arrivalOf,
  boundsOfPoints,
  DEPARTURE_CHOICES,
  departureIso,
  flaggedAlong,
  formatClock,
  formatKm,
  formatMin,
  gpsStop,
  roadsAlong,
  routePassesNear,
  segmentAtTap,
  VEHICLES,
  type DepartureChoice,
} from "../routing/model";
import { usePlaceSearch } from "../routing/usePlaceSearch";
import { useTrip } from "../routing/useTrip";
import { RerouteBanner } from "./RerouteBanner";
import { TripAlertCard } from "./TripAlertCard";
import { colourOf, RoadCard } from "./RoadCard";
import { shared, t } from "./shared";

type Field = "from" | "to";
const VEHICLE_WORDS: Record<Vehicle, TranslationKey> = { CAR: "vehCar", MOTORCYCLE: "vehMoto", FOOT: "vehFoot" };

/** Plan a route between two places, see the roads on it, and follow it with live reroute offers. */
export function RouteScreen({ locale, overview, avoid, signedIn = false, onBack }: { locale: Locale; overview?: Overview; signedIn?: boolean; /** A problem to steer around. */ avoid?: { lat: number; lon: number }; onBack: () => void }) {
  const say = t(locale);
  const [from, setFrom] = useState<Stop>();
  const [to, setTo] = useState<Stop>();
  const [field, setField] = useState<Field | null>("to");
  const [query, setQuery] = useState("");
  const [pinFor, setPinFor] = useState<Field | null>(null);
  const [pin, setPin] = useState<{ lat: number; lon: number }>();
  const [vehicle, setVehicle] = useState<Vehicle>("MOTORCYCLE");
  const [depart, setDepart] = useState<DepartureChoice>(0);
  const [route, setRoute] = useState<LiveRoute>();
  const [planning, setPlanning] = useState<"idle" | "busy" | "none" | "failed">("idle");
  const [tripId, setTripId] = useState<string>();
  const [picked, setPicked] = useState<{ name: string; stretchId: string; status?: string }>();
  const [here, setHere] = useState<{ lat: number; lon: number }>();
  const [noLocation, setNoLocation] = useState(false);
  const [avoidNote, setAvoidNote] = useState<TranslationKey>();

  // Start from where the person is, if they have already allowed location (never asks here).
  useEffect(() => {
    let live = true;
    void readFixIfAllowed().then((fix) => {
      if (!live) return;
      if (fix.ok) {
        const at = { lat: fix.fix.latitude, lon: fix.fix.longitude };
        setHere(at);
        setFrom((old) => old ?? gpsStop(at, say("routeMyLocation")));
      } else setNoLocation(true);
    });
    return () => {
      live = false;
    };
    // The label only matters when the position first arrives.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const found = usePlaceSearch(field ? query : "", here);

  const choose = useCallback((which: Field, stop: Stop) => {
    if (which === "from") setFrom(stop);
    else setTo(stop);
    setRoute(undefined);
    setTripId(undefined);
    setPlanning("idle");
    setQuery("");
    setPin(undefined);
    setPinFor(null);
    setField(which === "to" ? null : null);
  }, []);

  const useMyLocation = async () => {
    const fix = await readDeviceFix();
    if (!fix.ok) {
      setNoLocation(true);
      return;
    }
    const at = { lat: fix.fix.latitude, lon: fix.fix.longitude };
    setHere(at);
    choose("from", gpsStop(at, say("routeMyLocation")));
  };

  const confirmPin = async () => {
    if (!pin || !pinFor) return;
    let name = `${pin.lat.toFixed(4)}, ${pin.lon.toFixed(4)}`;
    try {
      const near = await nearestPlace(pin);
      if (near) name = near.name;
    } catch {
      /* the coordinates are a fine name */
    }
    choose(pinFor, { name, lat: pin.lat, lon: pin.lon, source: "map" });
  };

  const show = async () => {
    if (!from || !to) return;
    setPlanning("busy");
    setRoute(undefined);
    setTripId(undefined);
    setPicked(undefined);
    try {
      const a = { lat: from.lat, lon: from.lon }, b = { lat: to.lat, lon: to.lon };
      if (avoid) {
        // No "avoid" option on the server: plan the fastest and the safer route and keep the one that stays away.
        const [fast, safe] = await Promise.all([planRoute(a, b, vehicle, departureIso(depart)), planRoute(a, b, vehicle, departureIso(depart), "SAFEST")]);
        const fastHits = routePassesNear(fast, avoid);
        const safeHits = routePassesNear(safe, avoid);
        const useSafe = fastHits && !safeHits;
        setAvoidNote(!fastHits ? "avoidClear" : useSafe ? "avoidChanged" : "avoidBoth");
        setRoute(useSafe ? safe : fast);
      } else {
        setRoute(await planRoute(a, b, vehicle, departureIso(depart)));
      }
      setPlanning("idle");
    } catch (error) {
      const status = (error as { status?: number }).status;
      setPlanning(status === 422 ? "none" : "failed");
    }
  };

  const getPosition = useCallback(async () => {
    const fix = await readFixIfAllowed();
    return fix.ok ? { lat: fix.fix.latitude, lon: fix.fix.longitude } : undefined;
  }, []);
  const live = useTrip(tripId, getPosition);
  const shown = live.status?.route && tripId ? live.status.route : route;

  const notOk = useMemo(() => overview?.roads.layer?.features ?? [], [overview]);
  const flagged = useMemo(() => (shown ? flaggedAlong(shown, notOk) : []), [shown, notOk]);
  const lines = useMemo<MapLine[]>(() => {
    const out: MapLine[] = [];
    if (shown) out.push({ id: "route", coordinates: shown.geometry.coordinates, color: "#13787a", width: 7 });
    for (const f of notOk) out.push({ id: `road:${f.properties.road_stretch_id}`, coordinates: f.geometry.coordinates, color: ROAD_COLOURS[f.properties.status], width: 5 });
    return out;
  }, [shown, notOk]);
  const pins = useMemo<MapPin[]>(() => {
    const out: MapPin[] = [];
    if (from && from.source !== "gps") out.push({ id: "from", lat: from.lat, lon: from.lon, color: "#2f9e44", label: from.name });
    if (to) out.push({ id: "to", lat: to.lat, lon: to.lon, color: "#d92d3a", label: to.name });
    if (pin) out.push({ id: "pin", lat: pin.lat, lon: pin.lon, color: "#7048e8" });
    if (avoid) out.push({ id: "avoid", lat: avoid.lat, lon: avoid.lon, color: "#f08c00", label: "!" });
    return out;
  }, [from, to, pin, avoid]);
  const fit = useMemo(
    () => boundsOfPoints(shown ? shown.geometry.coordinates : [from, to].filter((s): s is Stop => Boolean(s)).map((s) => [s.lon, s.lat])),
    [shown, from, to],
  );
  const fitKey = `${shown?.id ?? ""}|${from?.lat}|${to?.lat}`;

  const onLinePress = (id: string, at: { lat: number; lon: number }) => {
    if (id.startsWith("road:")) {
      const stretchId = id.slice(5);
      const f = notOk.find((x) => x.properties.road_stretch_id === stretchId);
      setPicked({ name: f?.properties.name ?? "", stretchId, status: f?.properties.status });
    } else if (shown) {
      const segment = segmentAtTap(shown.geometry.coordinates, shown.road_segments, [at.lon, at.lat]);
      if (segment) setPicked({ name: segment.name, stretchId: segment.physical_segment_id });
    }
  };

  const proposal = live.status?.proposal;
  const roads = shown ? roadsAlong(shown) : [];
  const tripOn = Boolean(tripId);

  return (
    <View style={shared.page}>
      <View style={styles.header}>
        <Pressable onPress={onBack} accessibilityRole="button" accessibilityLabel={say("close")} hitSlop={10}>
          <Text style={styles.back}>←</Text>
        </Pressable>
        <Text style={styles.headerTitle}>{say("routeTitle")}</Text>
      </View>
      <ScrollView contentContainerStyle={styles.scroll} keyboardShouldPersistTaps="handled">
        {proposal && live.status && (
          <RerouteBanner locale={locale} proposal={proposal} onAccept={live.accept} onKeep={live.keep} />
        )}

        {avoid && (
          <Text style={avoidNote === "avoidBoth" ? shared.error : shared.ok} accessibilityRole="summary">
            {say("avoidBanner")} {avoidNote ? say(avoidNote) : ""}
          </Text>
        )}
        <View style={shared.card}>
          {(["from", "to"] as const).map((which) => {
            const stop = which === "from" ? from : to;
            const open = field === which;
            return (
              <View key={which}>
                <Pressable
                  onPress={() => {
                    setField(open ? null : which);
                    setQuery("");
                  }}
                  accessibilityRole="button"
                  style={[styles.stop, open && styles.stopOpen]}
                >
                  <View style={[styles.stopDot, { backgroundColor: which === "from" ? "#2f9e44" : "#d92d3a" }]} />
                  <View style={shared.flex}>
                    <Text style={shared.meta}>{say(which === "from" ? "routeFrom" : "routeTo")}</Text>
                    <Text style={styles.stopName} numberOfLines={1}>
                      {stop?.name ?? say("routeSearch")}
                    </Text>
                  </View>
                </Pressable>
                {open && (
                  <View style={styles.search}>
                    <TextInput
                      value={query}
                      onChangeText={setQuery}
                      placeholder={say("routeSearch")}
                      placeholderTextColor="#839197"
                      autoFocus
                      style={shared.input}
                      accessibilityLabel={say("routeSearch")}
                    />
                    {which === "from" && (
                      <Pressable onPress={useMyLocation} accessibilityRole="button" style={styles.option}>
                        <Text style={styles.optionText}>⌖ {say("routeMyLocation")}</Text>
                      </Pressable>
                    )}
                    <Pressable
                      onPress={() => {
                        setPinFor(which);
                        setPin(undefined);
                        setField(null);
                      }}
                      accessibilityRole="button"
                      style={styles.option}
                    >
                      <Text style={styles.optionText}>📍 {say("routeChooseOnMap")}</Text>
                    </Pressable>
                    {found.searching && <Text style={shared.meta}>{say("routeSearching")}</Text>}
                    {found.places.map((place) => (
                      <Pressable
                        key={place.id}
                        accessibilityRole="button"
                        style={styles.option}
                        onPress={() =>
                          choose(which, { name: place.name, detail: place.label, lat: place.lat, lon: place.lon, source: "search" })
                        }
                      >
                        <Text style={styles.optionText}>{locale === "ne" && place.secondary_name ? place.secondary_name : place.name}</Text>
                        <Text style={shared.meta} numberOfLines={1}>
                          {place.label}
                        </Text>
                      </Pressable>
                    ))}
                    {!found.searching && query.trim().length >= 2 && found.places.length === 0 && (
                      <Text style={shared.meta}>{say("routeNoPlaces")}</Text>
                    )}
                  </View>
                )}
              </View>
            );
          })}
          {noLocation && !from && <Text style={shared.meta}>{say("routeNoLocation")}</Text>}
        </View>

        <View style={styles.chips}>
          {VEHICLES.map((v) => (
            <Pressable
              key={v}
              onPress={() => {
                setVehicle(v);
                setRoute(undefined);
                setTripId(undefined);
              }}
              accessibilityRole="radio"
              accessibilityState={{ selected: vehicle === v }}
              style={[styles.chip, vehicle === v && styles.chipOn]}
            >
              <Text style={vehicle === v ? styles.chipTextOn : styles.chipText}>{say(VEHICLE_WORDS[v])}</Text>
            </Pressable>
          ))}
        </View>
        <Text style={shared.label}>{say("departLeave")}</Text>
        <View style={styles.chips}>
          {DEPARTURE_CHOICES.map((m) => (
            <Pressable
              key={m}
              onPress={() => {
                setDepart(m);
                setRoute(undefined);
                setTripId(undefined);
              }}
              accessibilityRole="radio"
              accessibilityState={{ selected: depart === m }}
              style={[styles.chip, depart === m && styles.chipOn]}
            >
              <Text style={depart === m ? styles.chipTextOn : styles.chipText}>{m === 0 ? say("departNow") : say("departIn", { m })}</Text>
            </Pressable>
          ))}
        </View>

        {!tripOn && (
          <PrimaryButton
            label={planning === "busy" ? say("routeFinding") : say("routeFind")}
            onPress={show}
            disabled={!from || !to || planning === "busy"}
          />
        )}
        {planning === "none" && <Text style={shared.error}>{say("routeNone")}</Text>}
        {planning === "failed" && <Text style={shared.error}>{say("routeFailed")}</Text>}

        <View style={styles.mapBox}>
          <GeoMap
            label="Route map"
            lines={lines}
            pins={pins}
            user={here}
            fit={fit}
            fitKey={fitKey}
            onLinePress={onLinePress}
            onPress={(at) => {
              if (pinFor) setPin(at);
              else setPicked(undefined);
            }}
          />
        </View>
        {pinFor && (
          <View style={shared.card}>
            <Text style={shared.meta}>{pin ? say("pinPlaced", { lat: pin.lat.toFixed(4), lon: pin.lon.toFixed(4) }) : say("routePinHint")}</Text>
            <View style={shared.row}>
              <View style={shared.flex}>
                <PrimaryButton label={say("routeUsePin")} onPress={confirmPin} disabled={!pin} />
              </View>
              <View style={shared.flex}>
                <PrimaryButton label={say("close")} onPress={() => setPinFor(null)} secondary />
              </View>
            </View>
          </View>
        )}
        {picked && (
          <RoadCard
            locale={locale}
            name={picked.name}
            stretchId={picked.stretchId}
            status={picked.status}
            onClose={() => setPicked(undefined)}
          />
        )}

        {shown && (
          <View style={shared.card} accessibilityLabel="Route summary">
            <Text style={styles.eta}>
              {formatMin(live.status && tripOn ? live.status.remaining_s : shown.duration_seconds)} · {formatKm(shown.distance_m)}
            </Text>
            <Text style={shared.title}>
              {say("routeArrive", { t: formatClock(live.status && tripOn ? live.status.eta : arrivalOf(shown)) })}
            </Text>
            <Text style={shared.meta}>{say("routeEstimate")}</Text>

            <Text style={shared.label}>{say("routeWarnings")}</Text>
            {flagged.length === 0 && shown.warnings.length === 0 ? (
              <Text style={shared.ok}>{say("routeClear")}</Text>
            ) : (
              <>
                {flagged.map((road) => (
                  <Pressable
                    key={road.stretchId}
                    onPress={() => setPicked({ name: road.name, stretchId: road.stretchId, status: road.status })}
                    accessibilityRole="button"
                    style={styles.flagRow}
                  >
                    <View style={[styles.flagDot, { backgroundColor: colourOf(road.status) }]} />
                    <Text style={styles.flagText}>{road.name || say("roadUnnamed")}</Text>
                  </Pressable>
                ))}
                {shown.warnings.map((w) => (
                  <Text key={w} style={shared.meta}>
                    • {w}
                  </Text>
                ))}
              </>
            )}

            {roads.length > 0 && (
              <>
                <Text style={shared.label}>{say("routeAlong")}</Text>
                <Text style={shared.meta}>{roads.slice(0, 12).join(" › ")}</Text>
              </>
            )}

            {from && to && !tripOn && <TripAlertCard locale={locale} from={from} to={to} vehicle={vehicle} safer={avoidNote === "avoidChanged"} signedIn={signedIn} />}

            {tripOn ? (
              <>
                <Text style={shared.ok}>
                  {say("routeFollowing")} · {live.channel === "stream" ? say("routeLive") : say("routePolling")}
                </Text>
                <PrimaryButton
                  label={say("routeEnd")}
                  onPress={() => {
                    setTripId(undefined);
                    setRoute(undefined);
                  }}
                  secondary
                />
              </>
            ) : (
              <PrimaryButton label={say("routeStart")} onPress={() => setTripId(shown.id)} />
            )}
          </View>
        )}
        {!shown && <Text style={shared.meta}>{say("roadTapHint")}</Text>}
      </ScrollView>
    </View>
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: 12,
    paddingHorizontal: 16,
    paddingVertical: 12,
    backgroundColor: "#fff",
    borderBottomWidth: 1,
    borderBottomColor: palette.line,
  },
  back: { color: palette.ink, fontSize: 24, fontWeight: "700" },
  headerTitle: { color: palette.ink, fontSize: 18, fontWeight: "800" },
  scroll: { padding: 16, gap: 12, paddingBottom: 40 },
  stop: { flexDirection: "row", alignItems: "center", gap: 10, paddingVertical: 8, minHeight: 48 },
  stopOpen: { borderBottomWidth: 1, borderBottomColor: palette.line },
  stopDot: { width: 12, height: 12, borderRadius: 6 },
  stopName: { color: palette.ink, fontSize: 15, fontWeight: "700" },
  search: { gap: 6, paddingVertical: 8 },
  option: { paddingVertical: 10, paddingHorizontal: 4, minHeight: 44, justifyContent: "center", gap: 2 },
  optionText: { color: palette.ink, fontSize: 14, fontWeight: "700" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  chip: {
    borderWidth: 1,
    borderColor: palette.line,
    borderRadius: 999,
    paddingHorizontal: 14,
    paddingVertical: 9,
    backgroundColor: "#fff",
    minHeight: 40,
    justifyContent: "center",
  },
  chipOn: { backgroundColor: palette.teal, borderColor: palette.teal },
  chipText: { color: palette.ink, fontSize: 13, fontWeight: "700" },
  chipTextOn: { color: "#fff", fontSize: 13, fontWeight: "800" },
  mapBox: { height: 320, borderRadius: 16, overflow: "hidden", borderWidth: 1, borderColor: palette.line },
  eta: { color: palette.ink, fontSize: 24, fontWeight: "800" },
  flagRow: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: 36 },
  flagDot: { width: 12, height: 12, borderRadius: 6 },
  flagText: { color: palette.ink, fontSize: 14, fontWeight: "700" },
});
