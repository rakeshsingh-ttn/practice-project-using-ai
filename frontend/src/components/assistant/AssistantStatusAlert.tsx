import Alert from "@mui/material/Alert";

import type { AssistantStatus } from "../../types";

interface AssistantStatusAlertProps {
  status: AssistantStatus;
}

/** Says which part is not working, instead of leaving the user to guess. */
export function AssistantStatusAlert({ status }: AssistantStatusAlertProps) {
  const problems = [
    status.model.ok ? null : `The AI model is not available: ${status.model.detail}.`,
    status.knowledge_base.ok
      ? null
      : `The support documents cannot be searched: ${status.knowledge_base.detail}.`,
    status.ticket_tools.ok
      ? null
      : "The ticket tools are not available, so tickets cannot be read or changed here.",
  ].filter(Boolean);

  if (problems.length === 0) {
    return null;
  }

  return (
    <Alert severity="warning" sx={{ mb: 2 }}>
      {problems.map((problem) => (
        <div key={problem}>{problem}</div>
      ))}
    </Alert>
  );
}
