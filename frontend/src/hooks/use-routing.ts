"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { compareRoutes, getRiskGrid, getRoutingContext, submitEvidence } from "@/lib/api/routing";
import type { Coordinate, NowcastFrame } from "@/types/routing";

export const useRoutingContext = () => useQuery({ queryKey: ["routing-context"], queryFn: getRoutingContext, staleTime: 300_000 });
export const useRiskGrid = (frame: NowcastFrame) => useQuery({ queryKey: ["risk-grid", frame], queryFn: () => getRiskGrid(frame), staleTime: 30_000 });
export const useRouteComparison = () => useMutation({ mutationFn: ({ origin, destination, frame }: { origin: Coordinate; destination: Coordinate; frame: NowcastFrame }) => compareRoutes(origin, destination, frame) });
export const useEvidenceSubmission = () => useMutation({ mutationFn: submitEvidence });
