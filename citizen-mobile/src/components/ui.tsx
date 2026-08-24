import type { ReactNode } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { verificationCopy } from "../domain";
import type { Severity, VerificationState } from "../types";

export const palette = {
  ink: "#183039",
  muted: "#65777d",
  line: "#dde5e5",
  surface: "#ffffff",
  wash: "#f1f5f4",
  teal: "#13787a",
  tealPale: "#e1f0ef",
  red: "#b93442",
  orange: "#d96836",
  amber: "#c38b28",
  green: "#348062",
  indigo: "#5550a6",
};
export const severityColor: Record<Severity, string> = {
  normal: palette.green,
  elevated: palette.amber,
  significant: palette.orange,
  severe: palette.red,
};
export function VerificationBadge({ state }: { state: VerificationState }) {
  const mark =
    state === "VERIFIED"
      ? "✓"
      : state === "FORECAST"
        ? "↗"
        : state === "AI_PROVISIONAL"
          ? "AI"
          : "●";
  return (
    <View
      style={[
        styles.badge,
        state === "VERIFIED"
          ? styles.verified
          : state === "AI_PROVISIONAL"
            ? styles.provisional
            : state === "FORECAST"
              ? styles.forecast
              : styles.community,
      ]}
      accessible
      accessibilityLabel={verificationCopy(state)}
    >
      <Text style={styles.badgeMark}>{mark}</Text>
      <Text style={styles.badgeText}>{state.replaceAll("_", " ")}</Text>
    </View>
  );
}
export function SeverityPill({ severity }: { severity: Severity }) {
  return (
    <View
      style={[
        styles.severity,
        { backgroundColor: `${severityColor[severity]}18` },
      ]}
    >
      <View
        style={[
          styles.severityDot,
          { backgroundColor: severityColor[severity] },
        ]}
      />
      <Text style={[styles.severityText, { color: severityColor[severity] }]}>
        {severity.toUpperCase()}
      </Text>
    </View>
  );
}
export function Sheet({
  children,
  tall = false,
}: {
  children: ReactNode;
  tall?: boolean;
}) {
  return (
    <View style={[styles.sheet, tall && styles.tallSheet]}>
      <View style={styles.handle} />
      <ScrollView
        contentContainerStyle={styles.sheetContent}
        showsVerticalScrollIndicator={false}
      >
        {children}
      </ScrollView>
    </View>
  );
}
export function PrimaryButton({
  label,
  onPress,
  disabled = false,
  secondary = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
  secondary?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.primaryButton,
        secondary && styles.secondaryButton,
        disabled && styles.disabled,
        pressed && styles.pressed,
      ]}
    >
      <Text
        style={[
          styles.primaryButtonText,
          secondary && styles.secondaryButtonText,
        ]}
      >
        {label}
      </Text>
    </Pressable>
  );
}
export function SectionTitle({
  eyebrow,
  title,
  right,
}: {
  eyebrow?: string;
  title: string;
  right?: ReactNode;
}) {
  return (
    <View style={styles.sectionTitle}>
      <View>
        {eyebrow && <Text style={styles.eyebrow}>{eyebrow}</Text>}
        <Text style={styles.sectionHeading}>{title}</Text>
      </View>
      {right}
    </View>
  );
}
const styles = StyleSheet.create({
  badge: {
    alignSelf: "flex-start",
    minHeight: 27,
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    paddingHorizontal: 8,
    borderRadius: 8,
    borderWidth: 1,
  },
  verified: { backgroundColor: "#e3f2eb", borderColor: "#9ccdb7" },
  provisional: { backgroundColor: "#fff2da", borderColor: "#e6bf74" },
  forecast: { backgroundColor: "#e7ebfa", borderColor: "#b8c0e4" },
  community: { backgroundColor: "#edf2f2", borderColor: "#c8d3d4" },
  badgeMark: { color: palette.ink, fontSize: 10, fontWeight: "800" },
  badgeText: {
    color: palette.ink,
    fontSize: 9,
    fontWeight: "800",
    letterSpacing: 0.4,
  },
  severity: {
    alignSelf: "flex-start",
    minHeight: 26,
    flexDirection: "row",
    alignItems: "center",
    gap: 5,
    paddingHorizontal: 8,
    borderRadius: 8,
  },
  severityDot: { width: 8, height: 8, borderRadius: 4 },
  severityText: { fontSize: 10, fontWeight: "800", letterSpacing: 0.5 },
  sheet: {
    position: "absolute",
    left: 0,
    right: 0,
    bottom: 0,
    maxHeight: "52%",
    borderTopLeftRadius: 24,
    borderTopRightRadius: 24,
    backgroundColor: palette.surface,
    shadowColor: "#142e38",
    shadowOpacity: 0.18,
    shadowRadius: 18,
    elevation: 16,
  },
  tallSheet: { maxHeight: "78%" },
  handle: {
    alignSelf: "center",
    width: 38,
    height: 4,
    marginTop: 8,
    borderRadius: 3,
    backgroundColor: "#cad5d6",
  },
  sheetContent: { paddingHorizontal: 18, paddingTop: 12, paddingBottom: 26 },
  primaryButton: {
    minHeight: 48,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 16,
    borderRadius: 14,
    backgroundColor: palette.teal,
  },
  secondaryButton: {
    borderWidth: 1,
    borderColor: "#b9c8c9",
    backgroundColor: palette.surface,
  },
  disabled: { opacity: 0.45 },
  pressed: { opacity: 0.8 },
  primaryButtonText: { color: "#fff", fontSize: 14, fontWeight: "700" },
  secondaryButtonText: { color: palette.ink },
  sectionTitle: {
    flexDirection: "row",
    alignItems: "flex-end",
    justifyContent: "space-between",
    marginBottom: 13,
  },
  eyebrow: {
    marginBottom: 3,
    color: palette.muted,
    fontSize: 10,
    fontWeight: "700",
    letterSpacing: 0.8,
    textTransform: "uppercase",
  },
  sectionHeading: {
    color: palette.ink,
    fontSize: 22,
    fontWeight: "800",
    letterSpacing: -0.4,
  },
});
