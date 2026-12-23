"use client";

import { useQuery } from "@tanstack/react-query";
import { getCivixDataset, getIncident } from "@/lib/api/client";
import { pollUnlessLive, useStreamState } from "@/lib/api/staff-events";

export function useCivixDataset() {
  const stream = useStreamState();
  return useQuery({ queryKey: ["civix", "dataset"], queryFn: getCivixDataset, staleTime: 30_000, refetchInterval: pollUnlessLive(stream), refetchIntervalInBackground: false });
}

export function useIncident(id: string) {
  return useQuery({ queryKey: ["civix", "incident", id], queryFn: () => getIncident(id), staleTime: 30_000 });
}
