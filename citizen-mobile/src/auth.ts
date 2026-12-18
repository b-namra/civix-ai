/**
 * The one place the app asks "who is signed in?".
 *
 * Civix has no citizen sign-in in this app yet. When the real login exists it
 * only needs to return its token here; nothing else in the app changes. Until
 * then requests carry no token and the server answers 401, which the report
 * queue shows as "sign-in needed" instead of pretending the report was sent.
 */
export async function getAuthToken(): Promise<string | undefined> {
  return undefined;
}
