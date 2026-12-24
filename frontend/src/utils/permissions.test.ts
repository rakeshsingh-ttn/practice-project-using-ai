import { describe, expect, it } from "vitest";

import { getSelectableStatuses, isStaff } from "./permissions";

const customer = { role: "requester" };
const agent = { role: "agent" };

describe("permissions", () => {
  it("test_customer_can_only_cancel_or_close", () => {
    expect(getSelectableStatuses("Open", customer)).toEqual(["Cancelled"]);
    expect(getSelectableStatuses("In Progress", customer)).toEqual(["Cancelled"]);
    expect(getSelectableStatuses("Resolved", customer)).toEqual(["Closed"]);
    expect(getSelectableStatuses("Closed", customer)).toEqual([]);
  });

  it("test_staff_get_every_workflow_transition", () => {
    expect(getSelectableStatuses("Open", agent)).toEqual(["In Progress", "Cancelled"]);
    expect(getSelectableStatuses("In Progress", agent)).toEqual([
      "Resolved",
      "Cancelled",
    ]);
  });

  it("test_unknown_role_is_not_staff", () => {
    expect(isStaff({ role: "Agent " })).toBe(false);
    expect(isStaff(null)).toBe(false);
  });
});
