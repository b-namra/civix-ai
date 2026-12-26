/** Scores are null until an incident has been scored; that is never shown as 0. */
export const NOT_SCORED = "Not scored yet";

/** "72%" for 0.72, or the plain "Not scored yet". */
export const percentText = (value: number | null | undefined): string => (value == null ? NOT_SCORED : `${Math.round(value * 100)}%`);

/** 72 for 0.72 on the 0 to 100 priority scale, or "Not scored yet". */
export const priorityText = (value: number | null | undefined): string => (value == null ? NOT_SCORED : `${Math.round(value * 100)}`);
