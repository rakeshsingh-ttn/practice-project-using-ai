import type { TicketStatus, User } from "../types";
import { getAllowedNextStatuses } from "./statusTransitions";

/**
 * These helpers only decide what to show. The API enforces the real rules
 * (backend/app/services/access_policy.py), so a hidden button is a convenience
 * for the user and not a security control.
 */
const STAFF_ROLES = ["agent", "admin"];

const REQUESTER_TARGET_STATUSES: TicketStatus[] = ["Closed", "Cancelled"];

export function isStaff(user: Pick<User, "role"> | null | undefined): boolean {
  return user != null && STAFF_ROLES.includes(user.role);
}

/** Next statuses this user can choose for a ticket they can open. */
export function getSelectableStatuses(
  current: TicketStatus,
  user: Pick<User, "role"> | null,
): TicketStatus[] {
  const next = getAllowedNextStatuses(current);
  return isStaff(user)
    ? next
    : next.filter((status) => REQUESTER_TARGET_STATUSES.includes(status));
}
