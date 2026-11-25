import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import ThemeControl from "./ThemeControl";

afterEach(() => {
  localStorage.removeItem("skillpool-theme");
  delete document.documentElement.dataset.theme;
  vi.unstubAllGlobals();
});

it("switches immediately, restores the saved choice, and follows OS changes in System mode", async () => {
  const query = Object.assign(new EventTarget(), { matches: true });
  vi.stubGlobal("matchMedia", vi.fn(() => query));
  const systemChangesTo = (matches: boolean) => act(() => {
    query.matches = matches;
    query.dispatchEvent(new Event("change"));
  });
  const user = userEvent.setup();
  const first = render(<ThemeControl />);
  const select = screen.getByRole("combobox", { name: "Color theme" });
  expect(select).toHaveValue("system");
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");

  await user.selectOptions(select, "light");
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
  systemChangesTo(false);
  systemChangesTo(true);
  expect(document.documentElement).toHaveAttribute("data-theme", "light");

  await user.selectOptions(select, "dark");
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  expect(localStorage.getItem("skillpool-theme")).toBe("dark");
  first.unmount();
  render(<ThemeControl />);
  const restored = screen.getByRole("combobox", { name: "Color theme" });
  expect(restored).toHaveValue("dark");

  await user.selectOptions(restored, "system");
  expect(localStorage.getItem("skillpool-theme")).toBe("system");
  systemChangesTo(false);
  expect(document.documentElement).toHaveAttribute("data-theme", "light");
  systemChangesTo(true);
  expect(document.documentElement).toHaveAttribute("data-theme", "dark");
});
