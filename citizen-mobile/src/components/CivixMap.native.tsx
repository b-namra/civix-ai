import MapView, { Circle, Heatmap, Marker, Polyline } from "react-native-maps";
import { StyleSheet, View } from "react-native";
import type { CitizenIncident, Coordinate, HeatZone, MapMode } from "../types";

export interface CivixMapProps {
  incidents: CitizenIncident[];
  zones: HeatZone[];
  mode: MapMode;
  userLocation?: Coordinate;
  selectedZoneId?: string;
  saferRoute?: boolean;
  onZonePress: (zone: HeatZone) => void;
  onIncidentPress: (incident: CitizenIncident) => void;
}
const colors = {
  normal: "#3a8d6a",
  elevated: "#d49a31",
  significant: "#e06b36",
  severe: "#b93442",
};

export function CivixMap({
  incidents,
  zones,
  mode,
  userLocation,
  selectedZoneId,
  saferRoute,
  onZonePress,
  onIncidentPress,
}: CivixMapProps) {
  const weights = zones.map((zone) => ({
    latitude: zone.coordinate.latitude,
    longitude: zone.coordinate.longitude,
    weight: mode === "rain" ? zone.rainfall : zone.score,
  }));
  return (
    <View style={styles.container} accessibilityLabel="Live public civic map">
      <MapView
        style={StyleSheet.absoluteFill}
        initialRegion={{
          latitude: 27.7,
          longitude: 85.325,
          latitudeDelta: 0.12,
          longitudeDelta: 0.13,
        }}
        showsUserLocation={Boolean(userLocation)}
        toolbarEnabled={false}
      >
        {mode !== "roads" && (
          <Heatmap
            points={weights}
            radius={46}
            opacity={0.68}
            gradient={{
              colors: ["#5eaa7d", "#f0cf63", "#ef823f", "#b93442"],
              startPoints: [0.1, 0.35, 0.65, 0.9],
              colorMapSize: 256,
            }}
          />
        )}
        {zones.map((zone) => (
          <Circle
            key={`${zone.id}-area`}
            center={zone.coordinate}
            radius={selectedZoneId === zone.id ? 650 : 420}
            fillColor={`${colors[zone.level]}25`}
            strokeColor={colors[zone.level]}
            strokeWidth={selectedZoneId === zone.id ? 3 : 1}
          />
        ))}
        {zones.map((zone) => (
          <Marker key={`${zone.id}-hit`} coordinate={zone.coordinate} onPress={() => onZonePress(zone)}>
            <View style={styles.zoneHit} />
          </Marker>
        ))}
        {incidents.map((incident) => (
          <Marker
            key={incident.id}
            coordinate={incident.coordinate}
            title={incident.title}
            description={incident.verification.replaceAll("_", " ")}
            pinColor={colors[incident.severity]}
            onPress={() => onIncidentPress(incident)}
          />
        ))}
        {saferRoute && (
          <Polyline
            coordinates={[
              { latitude: 27.6924, longitude: 85.3006 },
              { latitude: 27.696, longitude: 85.308 },
              { latitude: 27.701, longitude: 85.316 },
              { latitude: 27.705, longitude: 85.322 },
            ]}
            strokeColor="#247c70"
            strokeWidth={6}
          />
        )}
      </MapView>
    </View>
  );
}
const styles = StyleSheet.create({ container: { flex: 1, minHeight: 320 }, zoneHit: { width: 44, height: 44, borderRadius: 22, backgroundColor: "transparent" } });
