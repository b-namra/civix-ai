"use client";

import { useQuery } from "@tanstack/react-query";
import { getCivixDataset, getIncident } from "@/lib/api/client";

export function useCivixDataset() {
  return useQuery({ queryKey: ["civix", "dataset"], queryFn: getCivixDataset, staleTime: 30_000, refetchInterval: 60_000 });
}

export function useIncident(id: string) {
  return useQuery({ queryKey: ["civix", "incident", id], queryFn: () => getIncident(id), staleTime: 30_000 });
}
