import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Providers } from "@/app/providers";
import { CommandCenter } from "@/components/dashboard/command-center";
import { demoDataset } from "@/data/demo";

vi.mock("@/hooks/use-civix", () => ({
  useCivixDataset: () => ({ data: { ...demoDataset, incidents: [] }, isLoading: false, isError: false }),
}));
vi.mock("@/components/map/city-map", () => ({ CityMap: () => <div aria-label="Live municipality map" /> }));

describe("command centre on a database with no incidents", () => {
  it("renders, without a top-priority button, instead of crashing", () => {
    render(<Providers><CommandCenter /></Providers>);
    expect(screen.getByLabelText("Live municipality map")).toBeInTheDocument();
    expect(screen.queryByText("Top priority")).not.toBeInTheDocument();
  });
});
