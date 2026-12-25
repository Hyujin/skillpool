import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { Status } from "./Status";

it.each([
  ["verified", "success"], ["approved", "success"], ["separated", "success"],
  ["pending", "attention"], ["returned", "attention"], ["scheduled", "info"],
  ["separation_scheduled", "info"], ["rejected", "danger"], ["invalid", "danger"],
  ["inactive", "neutral"], ["unavailable", "neutral"], ["unknown", "neutral"],
])("shows %s using text, icon and %s styling", (state, tone) => {
  render(<Status state={state}>{state}</Status>);
  const status = screen.getByText(state).closest("[data-tone]");
  expect(status).toHaveAttribute("data-tone", tone);
  expect(status?.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
});
