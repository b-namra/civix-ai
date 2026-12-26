/** The app's single Auth instance, with the token in the phone's secure storage. */
import { Platform } from "react-native";
import * as SecureStore from "expo-secure-store";
import { API_URL } from "../report/config";
import { createAuth, type TokenStore } from "./core";

const KEY = "civix.session-token";

/** iOS Keychain / Android Keystore. */
const secureStore: TokenStore = {
  get: () => SecureStore.getItemAsync(KEY),
  set: (token) => SecureStore.setItemAsync(KEY, token),
  clear: () => SecureStore.deleteItemAsync(KEY),
};

/**
 * Web has no secure storage. The token is kept in memory only, so a page reload signs
 * out; it is deliberately not written to localStorage.
 */
let memoryToken: string | null = null;
const memoryStore: TokenStore = {
  get: async () => memoryToken,
  set: async (token) => {
    memoryToken = token;
  },
  clear: async () => {
    memoryToken = null;
  },
};

export const auth = createAuth({
  store: Platform.OS === "web" ? memoryStore : secureStore,
  apiUrl: API_URL,
  municipalityCode: process.env.EXPO_PUBLIC_CIVIX_MUNICIPALITY,
});

export { AuthError, type Account } from "./core";
export const getAuthToken = (): Promise<string | undefined> => auth.getToken();
