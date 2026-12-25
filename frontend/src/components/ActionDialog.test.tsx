import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { DialogActions, DialogTrigger } from "./ActionDialog";

afterEach(() => vi.restoreAllMocks());

function Example({ busy = false }) {
  return <DialogTrigger title="Correct placement" context="Employee 21" busy={busy}>
    <form>
      <label>Reason<input required /></label>
      <DialogActions busy={busy}><button disabled={busy}>Save</button></DialogActions>
    </form>
  </DialogTrigger>;
}

it("restores focus and scroll locking after a guarded discard", async () => {
  const user = userEvent.setup();
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  render(<Example />);
  const opener = screen.getByRole("button", { name: "Correct placement" });
  await user.click(opener);
  const dialog = screen.getByRole("dialog", { name: "Correct placement" });
  expect(within(dialog).getByRole("heading")).toHaveFocus();
  expect(document.documentElement.style.overflow).toBe("hidden");
  await user.type(screen.getByLabelText("Reason"), "Reviewed");
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  expect(screen.getByLabelText("Reason")).toHaveValue("Reviewed");
  await user.click(screen.getByRole("button", { name: "Cancel" }));
  expect(confirm).toHaveBeenCalledTimes(2);
  expect(opener).toHaveFocus();
  expect(document.documentElement.style.overflow).toBe("");
  await user.click(opener);
  expect(screen.getByLabelText("Reason")).toHaveValue("");
});

it("keeps a pending submission open until the mutation settles", async () => {
  const user = userEvent.setup();
  const { rerender } = render(<Example />);
  await user.click(screen.getByRole("button"));
  rerender(<Example busy />);
  const dialog = screen.getByRole("dialog");
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  expect(dialog).toBeInTheDocument();
  for (const button of within(dialog).getAllByRole("button")) expect(button).toBeDisabled();
  rerender(<Example />);
  await user.click(screen.getByRole("button", { name: "Close dialog" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});
