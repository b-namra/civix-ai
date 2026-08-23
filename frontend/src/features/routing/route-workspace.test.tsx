import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it, vi } from "vitest";
import { RouteWorkspace } from "./route-workspace";

vi.mock("./routing-map", () => ({ RoutingMap: () => <div aria-label="routing map" /> }));

function renderWorkspace() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={client}><RouteWorkspace /></QueryClientProvider>);
}

it("compares routes, starts navigation, and submits pending evidence", async () => {
  const user = userEvent.setup();
  renderWorkspace();
  await user.click(screen.getByRole("button", { name: /compare routes/i }));
  expect(await screen.findByText("Recommended safest")).toBeInTheDocument();
  expect(screen.getByText("Fastest")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /start navigation/i }));
  expect(screen.getByText("Simulated navigation")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /report road condition/i }));
  await user.type(screen.getByPlaceholderText(/what can you observe/i), "Water covers the bridge approach");
  await user.click(screen.getByRole("button", { name: /submit evidence/i }));
  await waitFor(() => expect(screen.getByText(/submitted with status pending/i)).toBeInTheDocument());
});

it("switches nowcast frames and exposes their provenance", async () => {
  const user = userEvent.setup();
  renderWorkspace();
  await user.click(screen.getByRole("button", { name: "Nowcast" }));
  await user.click(screen.getByRole("button", { name: "+3H" }));
  expect(screen.getByText("PREDICTED")).toBeInTheDocument();
  expect(await screen.findByText(/not actual flood extent/i)).toBeInTheDocument();
});
