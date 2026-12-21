import { useState } from "react";
import { Text, TextInput, View } from "react-native";
import { PrimaryButton, SectionTitle } from "../components/ui";
import type { Account, AuthError } from "../auth/core";
import type { Locale, TranslationKey } from "../i18n";
import { shared, t } from "./shared";

const errorWords: Record<string, TranslationKey> = {
  LOGIN_FAILED: "authFailed",
  USERNAME_TAKEN: "authTaken",
  INVALID_SIGNUP: "authInvalid",
  TOO_MANY_ATTEMPTS: "authTooMany",
  SIGN_IN_UNAVAILABLE: "authUnavailable",
  NETWORK: "authNetwork",
  NOT_A_CITIZEN: "authNotCitizen",
  SERVER: "authServer",
};

export function AccountPanel({
  locale,
  account,
  defaultMunicipality,
  onLogin,
  onRegister,
  onLogout,
}: {
  locale: Locale;
  account: Account | null;
  defaultMunicipality: string;
  onLogin: (username: string, password: string) => Promise<void>;
  onRegister: (input: {
    username: string;
    password: string;
    displayName: string;
    municipalityCode: string;
  }) => Promise<void>;
  onLogout: () => Promise<void>;
}) {
  const say = t(locale);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [municipality, setMunicipality] = useState(defaultMunicipality);
  const [problem, setProblem] = useState<TranslationKey>();
  const [waitMinutes, setWaitMinutes] = useState<number>();
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setProblem(undefined);
    try {
      await action();
      setPassword("");
    } catch (error) {
      const { code, retryAfterSeconds } = error as AuthError;
      const minutes = retryAfterSeconds && Math.ceil(retryAfterSeconds / 60);
      setWaitMinutes(minutes);
      setProblem(
        code === "TOO_MANY_ATTEMPTS" && minutes ? "authTooManyWait" : (errorWords[code] ?? "authServer"),
      );
    } finally {
      setBusy(false);
    }
  };

  if (account)
    return (
      <View style={shared.card}>
        <SectionTitle eyebrow={say("accountTitle")} title={account.displayName ?? account.username} />
        <Text style={shared.ok}>
          {say("signedInAs", { name: account.displayName ?? account.username })}
        </Text>
        <PrimaryButton label={say("signOut")} onPress={() => run(onLogout)} secondary disabled={busy} />
      </View>
    );

  return (
    <View style={shared.card}>
      <SectionTitle eyebrow={say("accountTitle")} title={mode === "login" ? say("signIn") : say("register")} />
      <Text style={shared.meta}>{say("accountIntro")}</Text>
      <Text style={shared.label}>{say("username")}</Text>
      <TextInput
        value={username}
        onChangeText={setUsername}
        autoCapitalize="none"
        autoCorrect={false}
        textContentType="username"
        style={shared.input}
        accessibilityLabel={say("username")}
      />
      <Text style={shared.label}>{say("password")}</Text>
      <TextInput
        value={password}
        onChangeText={setPassword}
        secureTextEntry
        autoCapitalize="none"
        textContentType={mode === "login" ? "password" : "newPassword"}
        style={shared.input}
        accessibilityLabel={say("password")}
      />
      {mode === "register" && (
        <>
          <Text style={shared.label}>{say("displayName")}</Text>
          <TextInput value={displayName} onChangeText={setDisplayName} style={shared.input} />
          <Text style={shared.label}>{say("municipalityCode")}</Text>
          <TextInput
            value={municipality}
            onChangeText={setMunicipality}
            autoCapitalize="none"
            autoCorrect={false}
            style={shared.input}
          />
          <Text style={shared.meta}>{say("citizenOnly")}</Text>
        </>
      )}
      {problem && <Text style={shared.error}>{say(problem, { m: waitMinutes ?? 0 })}</Text>}
      <PrimaryButton
        label={mode === "login" ? say("signIn") : say("register")}
        disabled={busy || username.trim().length < 3 || password.length < 1}
        onPress={() =>
          run(() =>
            mode === "login"
              ? onLogin(username, password)
              : onRegister({ username, password, displayName, municipalityCode: municipality }),
          )
        }
      />
      <Text
        style={[shared.title, { color: "#13787a" }]}
        accessibilityRole="button"
        onPress={() => setMode(mode === "login" ? "register" : "login")}
      >
        {mode === "login" ? say("needAccount") : say("haveAccount")}
      </Text>
    </View>
  );
}
