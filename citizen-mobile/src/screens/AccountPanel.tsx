import { useEffect, useRef, useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";
import { PrimaryButton, SectionTitle } from "../components/ui";
import type { Account, AuthError } from "../auth/core";
import type { Locale, TranslationKey } from "../i18n";
import { API_URL } from "../report/config";
import { readDeviceFix } from "../report/deviceLocation";
import {
  fetchMunicipalities,
  guessMunicipality,
  shortMunicipalityName,
  usernameProblem,
  type MunicipalityChoice,
} from "../auth/municipalities";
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
  onLogin,
  onRegister,
  onLogout,
}: {
  locale: Locale;
  account: Account | null;
  onLogin: (username: string, password: string) => Promise<void>;
  onRegister: (input: {
    username: string;
    password: string;
    displayName: string;
    municipalityCode?: string;
  }) => Promise<void>;
  onLogout: () => Promise<void>;
}) {
  const say = t(locale);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [municipality, setMunicipality] = useState("");
  const [choices, setChoices] = useState<MunicipalityChoice[]>();
  const [listFailed, setListFailed] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  const chosenByPerson = useRef(false);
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
        code === "TOO_MANY_ATTEMPTS" && minutes
          ? "authTooManyWait"
          : code === "INVALID_SIGNUP" && (error as Error).message === "Choose a municipality."
            ? "authChooseMunicipality"
            : (errorWords[code] ?? "authServer"),
      );
    } finally {
      setBusy(false);
    }
  };

  const registering = mode === "register" && !account;
  // The list comes from the server when the person opens the sign-up form.
  useEffect(() => {
    if (!registering || choices) return;
    let alive = true;
    fetchMunicipalities(API_URL)
      .then((list) => alive && setChoices(list))
      .catch(() => alive && setListFailed(true));
    return () => {
      alive = false;
    };
  }, [registering, choices]);
  // Pre-select from the phone's location, only if the person allows it and has not chosen yet.
  useEffect(() => {
    if (!registering || !choices || choices.length === 0 || chosenByPerson.current) return;
    let alive = true;
    readDeviceFix()
      .then((result) => (result.ok ? guessMunicipality(API_URL, result.fix, choices) : null))
      .then((code) => {
        if (alive && code && !chosenByPerson.current) setMunicipality(code);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [registering, choices]);
  const nameProblem = registering ? usernameProblem(username) : null;
  const chosen = choices?.find((m) => m.code === municipality);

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
      {nameProblem && (
        <Text style={shared.error} accessibilityRole="alert">
          {say(nameProblem)}
        </Text>
      )}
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
          <Text style={shared.label}>{say("municipality")}</Text>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={say("municipality")}
            accessibilityState={{ expanded: listOpen }}
            onPress={() => setListOpen(!listOpen)}
            style={shared.input}
          >
            <Text>
              {chosen
                ? shortMunicipalityName(chosen.name)
                : choices || listFailed
                  ? say("municipalityNotSure")
                  : say("municipalitiesLoading")}
              {"  ▾"}
            </Text>
          </Pressable>
          {listOpen &&
            [{ code: "", name: say("municipalityNotSure") }, ...(choices ?? [])].map((m) => (
              <Pressable
                key={m.code}
                accessibilityRole="menuitem"
                accessibilityState={{ selected: m.code === municipality }}
                onPress={() => {
                  chosenByPerson.current = true;
                  setMunicipality(m.code);
                  setListOpen(false);
                }}
                style={[shared.input, { justifyContent: "center", minHeight: 44 }]}
              >
                <Text style={{ fontWeight: m.code === municipality ? "700" : "400" }}>
                  {m.code ? shortMunicipalityName(m.name) : m.name}
                </Text>
              </Pressable>
            ))}
          <Text style={shared.meta}>{say(listFailed ? "municipalitiesFailed" : "municipalityHint")}</Text>
          <Text style={shared.meta}>{say("citizenOnly")}</Text>
        </>
      )}
      {problem && <Text style={shared.error}>{say(problem, { m: waitMinutes ?? 0 })}</Text>}
      <PrimaryButton
        label={mode === "login" ? say("signIn") : say("register")}
        disabled={busy || username.trim().length < 3 || password.length < 1 || nameProblem !== null}
        onPress={() =>
          run(() =>
            mode === "login"
              ? onLogin(username, password)
              : onRegister({ username, password, displayName, municipalityCode: municipality || undefined }),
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
