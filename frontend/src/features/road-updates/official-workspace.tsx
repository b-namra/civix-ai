"use client";

import { Suspense } from "react";
import { RoadControlScreen } from "@/features/roadcontrol/road-control";

/** Road control. The staff header (and its sign-out) comes from the staff shell. */
export function OfficialWorkspace() { return <Suspense fallback={null}><RoadControlScreen /></Suspense>; }
