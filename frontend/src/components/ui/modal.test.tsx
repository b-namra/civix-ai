import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { expect, it } from "vitest";
import { Modal } from "./modal";

function Host() {
  const [open, setOpen] = useState(false);
  return <><button onClick={() => setOpen(true)}>Open it</button>{open && <Modal title="Create thing" onClose={() => setOpen(false)}><input aria-label="First" /><button>Last</button></Modal>}</>;
}

it("opens as a labelled dialog, keeps Tab inside, closes on Escape and gives focus back", async () => {
  render(<Host />);
  const opener = screen.getByRole("button", { name: "Open it" });
  await userEvent.click(opener);
  const dialog = screen.getByRole("dialog", { name: "Create thing" });
  expect(dialog).toHaveAttribute("aria-modal", "true");
  expect(screen.getByLabelText("First")).toHaveFocus();
  await userEvent.tab(); await userEvent.tab(); // First -> Last -> close button -> wraps to the dialog's first
  await userEvent.tab();
  expect(dialog).toContainElement(document.activeElement as HTMLElement);
  await userEvent.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(opener).toHaveFocus();
});

it("closes from the close button", async () => {
  render(<Host />);
  await userEvent.click(screen.getByRole("button", { name: "Open it" }));
  await userEvent.click(screen.getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});
