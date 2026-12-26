import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Providers } from "@/app/providers";
import { demoDataset } from "@/data/demo";
import { IncidentInspector } from "./incident-inspector";

const client = vi.hoisted(() => ({
  isDemoData: false,
  uploadMediaAsset: vi.fn(),
  resolveIncident: vi.fn(),
}));

vi.mock("@/lib/api/client", async (original) => ({
  ...(await original<typeof import("@/lib/api/client")>()),
  get isDemoData() {
    return client.isDemoData;
  },
  uploadMediaAsset: client.uploadMediaAsset,
  resolveIncident: client.resolveIncident,
}));

async function openResolveForm() {
  const user = userEvent.setup();
  render(<Providers><IncidentInspector incident={demoDataset.incidents[0]!} /></Providers>);
  await user.click(screen.getByRole("button", { name: /Mark resolved/ }));
  await user.selectOptions(screen.getByLabelText("Resolution type"), "CLEARED");
  await user.type(screen.getByPlaceholderText(/What changed/), "Road cleared by ward team");
  return user;
}

const photo = new File([new Uint8Array([1, 2, 3])], "after.jpg", { type: "image/jpeg" });

describe("resolving an incident outside demo mode", () => {
  beforeEach(() => {
    client.isDemoData = false;
    client.uploadMediaAsset.mockReset().mockResolvedValue("asset-42");
    client.resolveIncident.mockReset().mockResolvedValue({});
  });

  it("keeps the resolve button off until an after-photo is chosen", async () => {
    const user = await openResolveForm();
    const button = screen.getByRole("button", { name: /Resolve & request/ });
    expect(button).toBeDisabled();
    await user.upload(screen.getByLabelText(/After-photo/), photo);
    expect(button).toBeEnabled();
    expect(screen.getByText(/after.jpg will be uploaded/)).toBeInTheDocument();
  });

  it("uploads the photo first, then resolves with its id", async () => {
    const user = await openResolveForm();
    await user.upload(screen.getByLabelText(/After-photo/), photo);
    await user.click(screen.getByRole("button", { name: /Resolve & request/ }));
    await waitFor(() => expect(client.resolveIncident).toHaveBeenCalled());
    expect(client.uploadMediaAsset).toHaveBeenCalledWith(photo);
    expect(client.resolveIncident).toHaveBeenCalledWith(expect.any(String), "CLEARED", "Road cleared by ward team", "asset-42");
    expect(client.uploadMediaAsset.mock.invocationCallOrder[0]).toBeLessThan(client.resolveIncident.mock.invocationCallOrder[0]!);
    expect(await screen.findByText(/pending community confirmation/)).toBeInTheDocument();
  });

  it("does not claim success when the upload fails, and does not resolve", async () => {
    client.uploadMediaAsset.mockRejectedValue(new Error("Photo upload failed (403)"));
    const user = await openResolveForm();
    await user.upload(screen.getByLabelText(/After-photo/), photo);
    await user.click(screen.getByRole("button", { name: /Resolve & request/ }));
    expect(await screen.findByText(/Photo upload failed/)).toBeInTheDocument();
    expect(client.resolveIncident).not.toHaveBeenCalled();
    expect(screen.queryByText(/pending community confirmation/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Resolve & request/ })).toBeEnabled(); // can try again
  });

  it("refuses a file that is not a JPEG or PNG", async () => {
    const user = userEvent.setup({ applyAccept: false });
    render(<Providers><IncidentInspector incident={demoDataset.incidents[0]!} /></Providers>);
    await user.click(screen.getByRole("button", { name: /Mark resolved/ }));
    await user.selectOptions(screen.getByLabelText("Resolution type"), "CLEARED");
    await user.type(screen.getByPlaceholderText(/What changed/), "Road cleared by ward team");
    await user.upload(screen.getByLabelText(/After-photo/), new File(["x"], "notes.pdf", { type: "application/pdf" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/JPEG or PNG/);
    expect(screen.getByRole("button", { name: /Resolve & request/ })).toBeDisabled();
  });
});

describe("resolving in demo mode", () => {
  it("still works without a photo", async () => {
    client.isDemoData = true;
    const user = await openResolveForm();
    expect(screen.getByRole("button", { name: /Resolve & request/ })).toBeEnabled();
    await user.click(screen.getByRole("button", { name: /Resolve & request/ }));
    expect(await screen.findByText(/pending community confirmation/)).toBeInTheDocument();
  });
});
