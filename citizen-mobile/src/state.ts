import { demoActivity, demoSavedAreas } from "./data/demo";
import type {
  AppTab,
  CitizenIncident,
  HeatZone,
  PublicAlert,
  ReportActivity,
  SavedArea,
} from "./types";

export interface CitizenState {
  tab: AppTab;
  selectedZone?: HeatZone;
  selectedIncident?: CitizenIncident;
  saferRoute: boolean;
  locationPermission: "checking" | "granted" | "denied";
  offline: boolean;
  activities: ReportActivity[];
  savedAreas: SavedArea[];
  deepLinkedAlert?: PublicAlert;
}
export type CitizenAction =
  | { type: "TAB"; tab: AppTab }
  | { type: "ZONE"; zone?: HeatZone }
  | { type: "INCIDENT"; incident?: CitizenIncident }
  | { type: "LOCATION"; permission: CitizenState["locationPermission"] }
  | { type: "ROUTE"; enabled: boolean }
  | { type: "NETWORK"; offline: boolean }
  | {
      type: "ALERT";
      alert: PublicAlert;
      incident?: CitizenIncident;
      zone?: HeatZone;
    }
  | { type: "REPORT_SUBMITTED"; activity: ReportActivity }
  | { type: "SAVE_AREA"; area: SavedArea };
export const initialCitizenState: CitizenState = {
  tab: "map",
  saferRoute: false,
  locationPermission: "checking",
  offline: false,
  activities: demoActivity,
  savedAreas: demoSavedAreas,
};
export function citizenReducer(
  state: CitizenState,
  action: CitizenAction,
): CitizenState {
  switch (action.type) {
    case "TAB":
      return {
        ...state,
        tab: action.tab,
        selectedIncident: undefined,
        selectedZone: undefined,
        saferRoute: false,
      };
    case "ZONE":
      return {
        ...state,
        tab: "map",
        selectedZone: action.zone,
        selectedIncident: undefined,
        saferRoute: false,
      };
    case "INCIDENT":
      return {
        ...state,
        tab: "map",
        selectedIncident: action.incident,
        selectedZone: undefined,
        saferRoute: false,
      };
    case "LOCATION":
      return { ...state, locationPermission: action.permission };
    case "ROUTE":
      return { ...state, saferRoute: action.enabled };
    case "NETWORK":
      return { ...state, offline: action.offline };
    case "ALERT":
      return {
        ...state,
        tab: "map",
        deepLinkedAlert: action.alert,
        selectedIncident: action.incident,
        selectedZone: action.incident ? undefined : action.zone,
      };
    case "REPORT_SUBMITTED":
      return {
        ...state,
        tab: "activity",
        activities: [action.activity, ...state.activities],
      };
    case "SAVE_AREA":
      return {
        ...state,
        savedAreas: state.savedAreas.some((item) => item.id === action.area.id)
          ? state.savedAreas
          : [...state.savedAreas, action.area],
      };
  }
}
