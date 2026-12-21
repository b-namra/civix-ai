import { useEffect, useMemo, useReducer, useState } from "react";
import * as Location from "expo-location";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import { loadPublicSituation } from "./src/api/client";
import { demoSituation } from "./src/data/demo";
import { translate, type Locale } from "./src/i18n";
import { citizenReducer, initialCitizenState } from "./src/state";
import { AlertsScreen, MapScreen, ProfileScreen } from "./src/screens";
import { AccountPanel } from "./src/screens/AccountPanel";
import { MyReportsScreen } from "./src/screens/MyReportsScreen";
import { ReportScreen } from "./src/screens/ReportScreen";
import { auth, type Account } from "./src/auth";
import { defaultTransport } from "./src/report/transport";
import { useReports } from "./src/useReports";
import { useAlerts } from "./src/alerts/useAlerts";
import { MyAlerts } from "./src/screens/MyAlerts";
import { palette } from "./src/components/ui";
import type { AppTab, Coordinate, PublicSituation } from "./src/types";

const tabs: { id: AppTab; mark: string }[] = [
  { id: "map", mark: "⌖" },
  { id: "alerts", mark: "◉" },
  { id: "report", mark: "+" },
  { id: "activity", mark: "↻" },
  { id: "profile", mark: "○" },
];

export default function App() {
  const [state, dispatch] = useReducer(citizenReducer, initialCitizenState);
  const [situation, setSituation] = useState<PublicSituation>(demoSituation);
  const [locale, setLocale] = useState<Locale>("en");
  const [lowBandwidth, setLowBandwidth] = useState(true);
  const [loading, setLoading] = useState(true);
  const [account, setAccount] = useState<Account | null>(null);
  const transport = useMemo(() => defaultTransport(), []);
  const reports = useReports(transport, account !== null);
  const myAlerts = useAlerts(transport.demo ? undefined : account?.username);

  // Pick up a session left from last time (it is checked with the server first).
  useEffect(() => {
    void auth.restore().then(setAccount);
  }, []);

  const goToAccount = () => dispatch({ type: "TAB", tab: "profile" });

  useEffect(() => {
    let active = true;
    void loadPublicSituation()
      .then((value) => {
        if (active) {
          setSituation(value);
          dispatch({ type: "NETWORK", offline: value.cached });
        }
      })
      .catch(() => {
        if (active) dispatch({ type: "NETWORK", offline: true });
      })
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    void Location.getForegroundPermissionsAsync().then(async (permission) => {
      if (permission.status !== "granted") {
        dispatch({ type: "LOCATION", permission: "denied" });
        return;
      }
      const current = await Location.getLastKnownPositionAsync();
      dispatch({ type: "LOCATION", permission: "granted" });
      if (current)
        void loadPublicSituation(
          current.coords.latitude,
          current.coords.longitude,
        ).then(setSituation);
    });
  }, []);
  const onLocation = (
    permission: "granted" | "denied",
    coordinate?: Coordinate,
  ) => {
    dispatch({ type: "LOCATION", permission });
    if (coordinate)
      void loadPublicSituation(coordinate.latitude, coordinate.longitude).then(
        setSituation,
      );
  };
  const openAlert = (alert: PublicSituation["alerts"][number]) =>
    dispatch({
      type: "ALERT",
      alert,
      incident: situation.incidents.find(
        (item) => item.id === alert.incidentId,
      ),
      zone: situation.zones.find((item) => item.id === alert.zoneId),
    });

  return (
    <SafeAreaProvider>
      <StatusBar style="dark" />
      <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
        <View style={[styles.app, Platform.OS === "web" && styles.webApp]}>
          <View style={styles.content} accessibilityLiveRegion="polite">
            {loading && (
              <View style={styles.loading}>
                <Text style={styles.loadingMark}>◎</Text>
                <Text style={styles.loadingText}>
                  {translate(locale, "loadingPublic")}
                </Text>
              </View>
            )}
            {!loading && state.tab === "map" && (
              <MapScreen
                situation={situation}
                locale={locale}
                selectedZone={state.selectedZone}
                selectedIncident={state.selectedIncident}
                saferRoute={state.saferRoute}
                locationPermission={state.locationPermission}
                onLocation={onLocation}
                onZone={(zone) => dispatch({ type: "ZONE", zone })}
                onIncident={(incident) =>
                  dispatch({ type: "INCIDENT", incident })
                }
                onSaferRoute={(enabled) => dispatch({ type: "ROUTE", enabled })}
                onReport={() => dispatch({ type: "TAB", tab: "report" })}
              />
            )}
            {!loading && state.tab === "alerts" && (
              <AlertsScreen
                alerts={situation.alerts}
                locale={locale}
                onAlert={openAlert}
                header={
                  transport.demo ? undefined : (
                    <MyAlerts
                      locale={locale}
                      signedIn={account !== null}
                      alerts={myAlerts}
                      onOpenAccount={goToAccount}
                    />
                  )
                }
              />
            )}
            {!loading && state.tab === "report" && (
              <ReportScreen
                locale={locale}
                signedIn={account !== null}
                demo={transport.demo}
                submit={reports.submit}
                onOpenAccount={goToAccount}
                onViewMine={() => dispatch({ type: "TAB", tab: "activity" })}
              />
            )}
            {!loading && state.tab === "activity" && (
              <MyReportsScreen
                locale={locale}
                signedIn={account !== null}
                demo={transport.demo}
                queued={reports.queued}
                mine={reports.mine}
                error={reports.mineError}
                loading={reports.loading}
                onRefresh={reports.refresh}
                onRetry={reports.retryNow}
                onDiscard={reports.discard}
                onAnswer={reports.answer}
                onOpenAccount={goToAccount}
              />
            )}
            {!loading && state.tab === "profile" && (
              <ProfileScreen
                locale={locale}
                onLocale={setLocale}
                savedAreas={state.savedAreas}
                onSave={(area) => dispatch({ type: "SAVE_AREA", area })}
                lowBandwidth={lowBandwidth}
                onLowBandwidth={setLowBandwidth}
                locationDenied={state.locationPermission === "denied"}
                accountPanel={
                  <AccountPanel
                    locale={locale}
                    account={account}
                    defaultMunicipality={process.env.EXPO_PUBLIC_CIVIX_MUNICIPALITY ?? ""}
                    onLogin={async (username, password) =>
                      setAccount(await auth.login(username, password))
                    }
                    onRegister={async (input) =>
                      setAccount(await auth.register(input))
                    }
                    onLogout={async () => {
                      await auth.logout();
                      setAccount(null);
                    }}
                  />
                }
              />
            )}
          </View>
          <View style={styles.tabBar} accessibilityRole="tablist">
            {tabs.map((tab) => {
              const active = state.tab === tab.id;
              const isReport = tab.id === "report";
              return (
                <Pressable
                  key={tab.id}
                  accessibilityRole="tab"
                  accessibilityState={{ selected: active }}
                  accessibilityLabel={translate(locale, tab.id)}
                  onPress={() => dispatch({ type: "TAB", tab: tab.id })}
                  style={[styles.tab, isReport && styles.reportTab]}
                >
                  <View
                    style={[
                      styles.tabMarkWrap,
                      isReport && styles.reportMarkWrap,
                      active && !isReport && styles.activeMarkWrap,
                    ]}
                  >
                    <Text
                      style={[
                        styles.tabMark,
                        isReport && styles.reportMark,
                        active && !isReport && styles.activeMark,
                      ]}
                    >
                      {tab.mark}
                    </Text>
                  </View>
                  <Text style={[styles.tabLabel, active && styles.activeLabel]}>
                    {translate(locale, tab.id)}
                  </Text>
                  {tab.id === "alerts" &&
                    (myAlerts.unread > 0 || situation.alerts.some((item) => !item.read)) && (
                      <View style={styles.unread} />
                    )}
                </Pressable>
              );
            })}
          </View>
        </View>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: "#f7f9f8" },
  app: { flex: 1, backgroundColor: "#f7f9f8" },
  webApp: {
    width: "100%",
    maxWidth: 500,
    alignSelf: "center",
    borderLeftWidth: 1,
    borderRightWidth: 1,
    borderColor: palette.line,
    shadowColor: "#15323d",
    shadowOpacity: 0.12,
    shadowRadius: 20,
  },
  content: { flex: 1 },
  loading: {
    ...StyleSheet.absoluteFill,
    zIndex: 100,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "#f7f9f8",
  },
  loadingMark: { color: palette.teal, fontSize: 46 },
  loadingText: {
    marginTop: 10,
    color: palette.ink,
    fontSize: 14,
    fontWeight: "700",
  },
  tabBar: {
    minHeight: 67,
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-around",
    paddingHorizontal: 4,
    paddingBottom: 3,
    borderTopWidth: 1,
    borderTopColor: palette.line,
    backgroundColor: "#fff",
  },
  tab: {
    minWidth: 60,
    alignItems: "center",
    justifyContent: "center",
    position: "relative",
  },
  reportTab: { marginTop: -20 },
  tabMarkWrap: {
    width: 34,
    height: 31,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: 11,
  },
  activeMarkWrap: { backgroundColor: palette.tealPale },
  reportMarkWrap: {
    width: 50,
    height: 50,
    borderRadius: 18,
    backgroundColor: palette.teal,
    shadowColor: palette.teal,
    shadowOpacity: 0.25,
    shadowRadius: 8,
    elevation: 8,
  },
  tabMark: { color: palette.muted, fontSize: 20, fontWeight: "700" },
  activeMark: { color: palette.teal },
  reportMark: { color: "#fff", fontSize: 28 },
  tabLabel: {
    marginTop: 2,
    color: palette.muted,
    fontSize: 9,
    fontWeight: "700",
  },
  activeLabel: { color: palette.teal },
  unread: {
    position: "absolute",
    right: 14,
    top: 1,
    width: 7,
    height: 7,
    borderRadius: 4,
    backgroundColor: palette.red,
    borderWidth: 1,
    borderColor: "#fff",
  },
});
