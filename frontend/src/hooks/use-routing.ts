"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { compareRoutes, getNetworkStatus, getRiskGrid, getRoutingContext, planLiveRoute, submitEvidence } from "@/lib/api/routing";
import type { Coordinate, NowcastFrame, Vehicle } from "@/types/routing";

export const useRoutingContext = () => useQuery({ queryKey: ["routing-context"], queryFn: getRoutingContext, staleTime: 300_000 });
export const useRiskGrid = (frame: NowcastFrame) => useQuery({ queryKey: ["risk-grid", frame], queryFn: () => getRiskGrid(frame), staleTime: 30_000 });
export const useRouteComparison = () => useMutation({ mutationFn: ({ origin, destination, frame }: { origin: Coordinate; destination: Coordinate; frame: NowcastFrame }) => compareRoutes(origin, destination, frame) });
export const useEvidenceSubmission = () => useMutation({ mutationFn: submitEvidence });
export const useNetworkStatus = () => useQuery({ queryKey: ["road-network"], queryFn: getNetworkStatus, staleTime: 60_000, retry: false });
export const useLiveRoute = () => useMutation({ mutationFn: ({ origin, destination, vehicle, departAt }: { origin: Coordinate; destination: Coordinate; vehicle: Vehicle; departAt?: string }) => planLiveRoute(origin, destination, vehicle, departAt) });
