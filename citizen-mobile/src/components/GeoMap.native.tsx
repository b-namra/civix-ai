import { useEffect, useRef } from "react";
import { StyleSheet, View } from "react-native";
import MapView, { Circle, Marker, Polygon, Polyline } from "react-native-maps";
import type { GeoMapProps } from "./GeoMap";

/** The phone's map (react-native-maps). The web build uses MapLibre. */
export function GeoMap({ heat = [], lines = [], pins = [], user, fit, fitKey, bottomPad = 0, onPress, onLinePress, label, onPinPress, onHeatPress, onView }: GeoMapProps) {
  const view = useRef<MapView>(null);
  useEffect(() => {
    if (!fit || !view.current) return;
    view.current.fitToCoordinates(
      [
        { latitude: fit[1], longitude: fit[0] },
        { latitude: fit[3], longitude: fit[2] },
      ],
      { edgePadding: { top: 70, left: 40, right: 40, bottom: 40 + bottomPad }, animated: true },
    );
    // Only when the key changes: the bounds are a new array on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);
  return (
    <View style={styles.map} accessibilityLabel={label ?? "Map"}>
      <MapView
        ref={view}
        style={StyleSheet.absoluteFill}
        initialRegion={{ latitude: 27.705, longitude: 85.325, latitudeDelta: 0.12, longitudeDelta: 0.13 }}
        showsUserLocation={Boolean(user)}
        toolbarEnabled={false}
        onRegionChangeComplete={(region) =>
          onView?.([
            region.longitude - region.longitudeDelta / 2,
            region.latitude - region.latitudeDelta / 2,
            region.longitude + region.longitudeDelta / 2,
            region.latitude + region.latitudeDelta / 2,
          ])
        }
        onPress={(event) =>
          onPress?.({ lat: event.nativeEvent.coordinate.latitude, lon: event.nativeEvent.coordinate.longitude })
        }
      >
        {heat.map((cell) => (
          <Polygon
            key={cell.cell_id}
            coordinates={[
              { latitude: cell.bounds.south, longitude: cell.bounds.west },
              { latitude: cell.bounds.south, longitude: cell.bounds.east },
              { latitude: cell.bounds.north, longitude: cell.bounds.east },
              { latitude: cell.bounds.north, longitude: cell.bounds.west },
            ]}
            fillColor={`rgba(217, 45, 58, ${(0.18 + 0.5 * cell.intensity).toFixed(2)})`}
            strokeWidth={0}
            tappable={Boolean(onHeatPress)}
            onPress={() => onHeatPress?.(cell.cell_id)}
          />
        ))}
        {lines.map((line) => (
          <Polyline
            key={line.id}
            coordinates={line.coordinates.map((c) => ({ latitude: c[1]!, longitude: c[0]! }))}
            strokeColor={line.color}
            strokeWidth={line.width ?? 5}
            lineDashPattern={line.dashed ? [10, 8] : undefined}
            tappable={Boolean(onLinePress)}
            onPress={(event) =>
              onLinePress?.(line.id, {
                lat: event.nativeEvent.coordinate?.latitude ?? 0,
                lon: event.nativeEvent.coordinate?.longitude ?? 0,
              })
            }
          />
        ))}
        {pins.map((pin) => (
          <Marker key={pin.id} coordinate={{ latitude: pin.lat, longitude: pin.lon }} pinColor={pin.color} title={pin.label} onPress={() => onPinPress?.(pin.id)} />
        ))}
        {user && <Circle center={{ latitude: user.lat, longitude: user.lon }} radius={25} fillColor="rgba(28,126,214,0.35)" strokeColor="#1c7ed6" />}
      </MapView>
    </View>
  );
}
const styles = StyleSheet.create({ map: { flex: 1, minHeight: 240 } });
