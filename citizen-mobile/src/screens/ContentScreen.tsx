import { Pressable, ScrollView, Text } from "react-native";
import { getContent } from "../account/api";
import { useRemote } from "../account/useRemote";
import { SectionTitle, palette } from "../components/ui";
import type { Locale } from "../i18n";
import { shared, t } from "./shared";

/** The help or about page, in the person's language, from GET /content/{key}. */
export function ContentScreen({ locale, pageKey, onBack }: { locale: Locale; pageKey: "help" | "about"; onBack: () => void }) {
  const say = t(locale);
  const page = useRemote(() => getContent(pageKey));
  const body = page.data?.[locale];
  return (
    <ScrollView style={shared.page} contentContainerStyle={shared.content}>
      <Pressable onPress={onBack} accessibilityRole="button" style={{ minHeight: 44, justifyContent: "center" }}>
        <Text style={{ color: palette.teal, fontWeight: "800" }}>← {say("contentBack")}</Text>
      </Pressable>
      {page.failed && <Text style={shared.error}>{say("loadFailedHere")}</Text>}
      {body && (
        <>
          <SectionTitle title={body.title} />
          {body.sections.map((section) => (
            <Text key={section.id} style={shared.intro}>
              <Text style={shared.title}>{section.heading + "\n"}</Text>
              {section.body}
            </Text>
          ))}
        </>
      )}
    </ScrollView>
  );
}
