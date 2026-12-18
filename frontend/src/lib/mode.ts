/**
 * Demo mode is opt-in: only NEXT_PUBLIC_CIVIX_DATA_MODE=demo shows the simulated command
 * centre and demo routes. Anything else is live mode, which shows real API data or nothing.
 */
export const IS_DEMO = process.env.NEXT_PUBLIC_CIVIX_DATA_MODE === "demo";
