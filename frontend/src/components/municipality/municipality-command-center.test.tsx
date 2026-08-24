import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Providers, useWorkspace } from "@/app/providers";
import { CommandCenter } from "@/components/dashboard/command-center";
import { demoDataset } from "@/data/demo";

vi.mock("@/hooks/use-civix", () => ({ useCivixDataset: () => ({ data: demoDataset, isLoading: false, isError: false }) }));
vi.mock("@/components/map/city-map", () => ({ CityMap: ({ onHeatSelect, heatCells }: { onHeatSelect?: (cell: NonNullable<typeof demoDataset.heatCells>[number]) => void; heatCells?: NonNullable<typeof demoDataset.heatCells> }) => <div aria-label="Live municipality map"><button onClick={() => heatCells?.[0] && onHeatSelect?.(heatCells[0])}>Select Teku heat zone</button></div> }));

function RoleSetter({ viewer = false }: { viewer?: boolean }) {
  const { role, setRole } = useWorkspace();
  return <button onClick={() => setRole(viewer ? "VIEWER" : "MUNICIPAL_ADMIN")}>Role {role}</button>;
}

function renderCenter(viewer = false) { return render(<Providers><RoleSetter viewer={viewer} /><CommandCenter /></Providers>); }

describe("municipality command centre", () => {
  it("loads the live map, opens layers through the map contract, and explains a selected heat zone", async () => {
    const user = userEvent.setup();
    renderCenter();
    expect(screen.getByLabelText("Live municipality map")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Select Teku heat zone" }));
    expect(screen.getByRole("complementary", { name: "Heatmap explanation" })).toHaveTextContent("Why this area has this value");
    expect(screen.getByText("Contributing incidents")).toBeInTheDocument();
  });

  it("opens an incident inspector and records review, alert, routing and resolution actions", async () => {
    const user = userEvent.setup();
    renderCenter();
    await user.click(screen.getByText("Top priority"));
    expect(screen.getByRole("complementary", { name: "Incident inspector" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Verify" }));
    expect(screen.getByText(/Verification recorded/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve & publish" }));
    expect(screen.getByText(/Alert approved/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve restriction" }));
    expect(screen.getByText(/road restriction approved/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Mark resolved/ }));
    await user.selectOptions(screen.getByLabelText("Resolution type"), "CLEARED");
    await user.type(screen.getByPlaceholderText(/What changed/), "Road cleared by ward team");
    await user.click(screen.getByRole("button", { name: /Resolve & request/ }));
    expect(screen.getByText(/pending community confirmation/)).toBeInTheDocument();
  });

  it("requires a suppression reason and explanation", async () => {
    const user = userEvent.setup();
    renderCenter();
    await user.click(screen.getByText("Top priority"));
    await user.selectOptions(screen.getByLabelText("Change public state"), "SUPPRESSED");
    const submit = screen.getByRole("button", { name: "Record suppression" });
    expect(submit).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Suppression reason"), "PRIVACY");
    await user.type(screen.getByPlaceholderText(/Explain why/), "Contributor privacy requires redaction");
    expect(submit).toBeEnabled();
  });

  it("prevents unauthorized review and approval actions", async () => {
    const user = userEvent.setup();
    renderCenter(true);
    await user.click(screen.getByRole("button", { name: /Role MUNICIPAL_ADMIN/ }));
    await user.click(screen.getByText("Top priority"));
    expect(screen.getByRole("button", { name: "Verify" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approve & publish" })).toBeDisabled();
    expect(screen.getByText(/read-only/)).toBeInTheDocument();
  });

  it("switches to the exact citizen-facing public preview", async () => {
    const user = userEvent.setup();
    renderCenter();
    await user.click(screen.getByRole("button", { name: /Public view/ }));
    expect(screen.getByRole("button", { name: /Exit public view/ })).toBeInTheDocument();
  });
});
