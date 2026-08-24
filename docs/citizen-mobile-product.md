# Citizen Civix Mobile Product

## Product boundary and navigation

Citizen Civix is a separate Expo application in `citizen-mobile/`; it is not a responsive copy of municipal operations. Its five calm, task-oriented destinations are Map, Alerts, Report, Activity and Profile. The map is the default and occupies the available surface above a compact tab bar. Municipal review queues, hydrology administration, provider controls and internal scores are intentionally absent.

## Map behavior

The native application uses `react-native-maps` for platform mapping, incident markers, heat points and safer-route geometry. The web target uses MapLibre with the same public incident and heat-zone contract. Both default to Kathmandu while permitting location recentering.

If foreground location is unavailable or denied, the application remains usable through municipality selection, place search, saved areas and free map exploration. Location is described as an optional improvement to Around You.

The five public modes are Overall, Roads, Rain, Water and Hazards. Overall is the default. Rain separates the observed `NOW` frame from unmistakable `FORECAST` +1h and +3h frames. Unsupported advanced layers are not presented as live data.

## Heatmap semantics

Public heatmap values are derived server-side solely from incidents already allowed by the public visibility policy. Internal heat cells are never exposed because they may contain private contributors. The public endpoint emits severity, impact, confidence, recency, verification and published road-disruption components with explanations and a score version.

MapLibre and the native heat layer blend those safe points visually. Selecting a zone always opens an explanation sheet containing the semantic condition (`NORMAL`, `ELEVATED`, `SIGNIFICANT`, or `SEVERE`), causes, verification, observation counts, environmental context, freshness and sources. Red indicates a severe combined disruption; it is not automatically labelled danger.

## Evidence and provenance

Incident details distinguish `VERIFIED`, `COMMUNITY_REPORTED`, `AI_PROVISIONAL` and `FORECAST` with both text and visual marks. AI-only evidence is never styled as an official warning. Evidence cards show source category, approximate location, timestamp and corroboration count. Only privacy-processed public media keys returned by the backend may be rendered; contributor identities remain private and video never autoplays.

## Reporting

The report path supports camera or library selection, a short optional description, location and timestamp, simple AI confirmation/correction, and an idempotent observation command. Media selection requests minimum necessary permissions, compresses selected media through the Image Picker quality policy, and limits video duration. The backend remains responsible for MIME/size/hash enforcement, private direct upload, malware/privacy processing, fusion and model inference.

After submission the UI explains either that the observation strengthened an existing incident or that a new incident awaits verification. It never treats duplicate evidence as wasted effort.

## Alerts

Alerts are geographically relevant to current or saved areas and distinguish verified alerts from community conditions. A tap deep-links to the exact public incident or zone on the map. Production delivery uses the backend subscription and notification entities; the client does not broadcast municipal drafts or unapproved alerts.

## Routing

A safer route is offered only when a selected public incident materially affects a road. The sheet shows added distance/time, hazard avoided, freshness, and whether the restriction is officially verified or provisional. An AI proposal is never presented as an official closure. Routing remains contextual rather than a permanent competing navigation product.

## Activity and saved areas

Activity presents the citizen’s report lifecycle in plain language from submission through resolution, highlights observations that strengthened existing incidents, and hosts limited, non-nagging verification requests. Home, Work, University and custom saved areas support relevant alerts without continuous foreground location.

## Privacy and authentication

Public APIs exclude names, contact details, user identifiers, raw media and internal audit data. Approximate locations and redacted variants are used for public evidence. Authenticated report submission expects a mobile OIDC bearer token to be validated or exchanged by the deployment identity gateway before reaching Civix’s trusted identity boundary; no shared proxy secret is embedded in the app.

## Low bandwidth and resilience

The client caches the most recent public situation, reports when cached data is shown, uses compact incident/heat responses, limits and compresses media, avoids autoplay, and uses idempotent client report identifiers. Failed submissions can remain in the Activity queue for exponential-backoff retry. A production service worker or native background task may extend the current cache and queue boundary.

## Internationalization and accessibility

Navigation and core task language use an English/Nepali key catalogue; Nepali coverage can grow without rewriting components. Controls have accessibility roles, labels, selection state and large touch targets. Severity and verification use text/shape as well as colour. Text scaling is left to React Native platform defaults, and error/permission states remain explicit.

## Relationship with municipal operations

Both products consume the same canonical incidents, public visibility decisions, evidence provenance, alerts and authoritative road states. The municipality application reviews and publishes; the citizen application only consumes the resulting public allowlist and contributes new observations or limited community verification. Business policy stays on the backend.
