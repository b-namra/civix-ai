import { useCallback, useEffect, useMemo, useState } from "react";
import { Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";
import { StatusBar } from "expo-status-bar";
import { translate, type Locale } from "./src/i18n";
import { AccountPanel } from "./src/screens/AccountPanel";
import { AlertsTab } from "./src/screens/AlertsTab";
import { HomeScreen } from "./src/screens/HomeScreen";
import { MyAlerts } from "./src/screens/MyAlerts";
import { MyReportsScreen } from "./src/screens/MyReportsScreen";
import { Onboarding } from "./src/screens/Onboarding";
import { ProfileTab } from "./src/screens/ProfileTab";
import { ReportScreen } from "./src/screens/ReportScreen";
import { RouteScreen } from "./src/screens/RouteScreen";
import { auth, type Account } from "./src/auth";
import { defaultTransport } from "./src/report/transport";
import { useReports } from "./src/useReports";
import { useAlerts } from "./src/alerts/useAlerts";
import { useOverview } from "./src/overview/useOverview";
import { DEFAULT_PREFS, loadPrefs, savePrefs, type Prefs } from "./src/prefs/store";
import { palette } from "./src/components/ui";

type Tab = "home" | "alerts" | "report" | "activity" | "profile";
const tabs: { id: Tab; mark: string }[] = [
  { id: "home", mark: "⌂" },
  { id: "alerts", mark: "◉" },
  { id: "report", mark: "+" },
  { id: "activity", mark: "↻" },
  { id: "profile", mark: "○" },
];

export default function App() {
  const [prefs, setPrefs] = useState<Prefs>(DEFAULT_PREFS);
  const [ready, setReady] = useState(false);
  const [tab, setTab] = useState<Tab>("home");
  const [routing, setRouting] = useState(false);
  // A problem to steer around, set from a problem card on the home map.
  const [avoid, setAvoid] = useState<{ lat: number; lon: number }>();
  const [account, setAccount] = useState<Account | null>(null);
  const transport = useMemo(() => defaultTransport(), []);
  const reports = useReports(transport, account !== null);
  const myAlerts = useAlerts(transport.demo ? undefined : account?.username);
  const city = useOverview();
  const locale = prefs.locale;

  const change = useCallback((patch: Partial<Prefs>) => {
    setPrefs((old) => {
      const next = { ...old, ...patch };
      void savePrefs(next);
      return next;
    });
  }, []);

  // Pick up what was saved last time: language, onboarding, and a session (checked with the server).
  useEffect(() => {
    void Promise.all([loadPrefs(), auth.restore()]).then(([saved, restored]) => {
      setPrefs(saved);
      setAccount(restored);
      setReady(true);
    });
  }, []);

  const accountPanel = (
    <AccountPanel
      locale={locale}
      account={account}
      onLogin={async (username, password) => setAccount(await auth.login(username, password))}
      onRegister={async (input) => setAccount(await auth.register(input))}
      onLogout={async () => {
        await auth.logout();
        setAccount(null);
      }}
    />
  );
  const goToAccount = () => setTab("profile");
  const go = (next: Tab) => {
    setRouting(false);
    setTab(next);
  };

  if (!ready)
    return (
      <View style={styles.loading}>
        <Text style={styles.loadingMark}>◎</Text>
      </View>
    );

  return (
    <SafeAreaProvider>
      <StatusBar style="dark" />
      <SafeAreaView style={styles.safe} edges={["top", "left", "right"]}>
        <View style={[styles.app, Platform.OS === "web" && styles.webApp]}>
          {!prefs.onboarded ? (
            <Onboarding
              locale={locale}
              onLocale={(next: Locale) => change({ locale: next })}
              accountPanel={accountPanel}
              signedIn={account !== null}
              onFinish={(guest) => change({ onboarded: true, guest })}
            />
          ) : (
            <>
              <View style={styles.content} accessibilityLiveRegion="polite">
                {prefs.guest && !account && (
                  <Text style={styles.guest} accessibilityRole="summary">
                    {translate(locale, "guestBanner")}
                  </Text>
                )}
                {routing ? (
                  <RouteScreen locale={locale} overview={city.overview} avoid={avoid} signedIn={account !== null} onBack={() => { setRouting(false); setAvoid(undefined); }} />
                ) : (
                  <>
                    {tab === "home" && (
                      <HomeScreen
                        locale={locale}
                        overview={city.overview}
                        loading={city.loading}
                        failed={city.failed}
                        onReload={city.reload}
                        signedIn={account !== null}
                        onAvoid={(at) => {
                          setAvoid(at);
                          setRouting(true);
                        }}
                        onPlan={() => setRouting(true)}
                        onReport={() => go("report")}
                      />
                    )}
                    {tab === "alerts" && (
                      <AlertsTab
                        locale={locale}
                        overview={city.overview}
                        signedIn={account !== null}
                        mine={
                          transport.demo ? null : (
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
                    {tab === "report" && (
                      <ReportScreen
                        locale={locale}
                        signedIn={account !== null}
                        demo={transport.demo}
                        submit={reports.submit}
                        mine={reports.mine}
                        onRefresh={reports.refresh}
                        onOpenAccount={goToAccount}
                        onViewMine={() => go("activity")}
                      />
                    )}
                    {tab === "activity" && (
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
                    {tab === "profile" && (
                      <ProfileTab
                        locale={locale}
                        onLocale={(next) => change({ locale: next })}
                        guest={prefs.guest && !account}
                        signedIn={account !== null}
                        onDeleted={async () => {
                          await auth.logout().catch(() => undefined);
                          setAccount(null);
                        }}
                        accountPanel={accountPanel}
                      />
                    )}
                  </>
                )}
              </View>
              <View style={styles.tabBar} accessibilityRole="tablist">
                {tabs.map((item) => {
                  const active = tab === item.id;
                  const isReport = item.id === "report";
                  const label = translate(locale, item.id === "home" ? "home" : item.id);
                  return (
                    <Pressable
                      key={item.id}
                      accessibilityRole="tab"
                      accessibilityState={{ selected: active }}
                      accessibilityLabel={label}
                      onPress={() => go(item.id)}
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
                          style={[styles.tabMark, isReport && styles.reportMark, active && !isReport && styles.activeMark]}
                        >
                          {item.mark}
                        </Text>
                      </View>
                      <Text style={[styles.tabLabel, active && styles.activeLabel]}>{label}</Text>
                      {item.id === "alerts" && myAlerts.unread > 0 && <View style={styles.unread} />}
                    </Pressable>
                  );
                })}
              </View>
            </>
          )}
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
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "#f7f9f8",
  },
  guest: {
    backgroundColor: "#fff7e6",
    color: palette.ink,
    fontSize: 12,
    fontWeight: "700",
    paddingHorizontal: 14,
    paddingVertical: 6,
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
    fontSize: 11,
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
