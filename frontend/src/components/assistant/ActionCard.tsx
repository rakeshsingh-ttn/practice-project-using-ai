import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type {
  AssistantAction,
  AssistantActionStatus,
  DecisionPayload,
} from "../../types";

interface ActionCardProps {
  action: AssistantAction;
  /** False for older messages, where the question can no longer be answered. */
  canDecide: boolean;
  isDeciding: boolean;
  onDecide: (payload: DecisionPayload) => void;
}

const OUTCOMES: Partial<Record<AssistantActionStatus, string>> = {
  done: "Done",
  cancelled: "Not done",
  refused: "Not allowed",
  unknown: "Result unknown",
};

/** Shows exactly what will be sent, and asks the user to confirm it. */
export function ActionCard({
  action,
  canDecide,
  isDeciding,
  onDecide,
}: ActionCardProps) {
  const outcome = OUTCOMES[action.status];
  const hasSimilar = action.similar_tickets.length > 0;

  if (action.fields.length === 0 && !canDecide && !outcome) {
    return null;
  }

  return (
    <Box
      sx={{ mt: 1.5, p: 2, border: 1, borderColor: "divider", borderRadius: 1 }}
      role="group"
      aria-label="Proposed change"
    >
      <Stack spacing={1}>
        {action.fields.map((field) => (
          <div key={field.label}>
            <Typography variant="caption" color="text.secondary">
              {field.label}
            </Typography>
            <Typography
              variant="body2"
              sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}
            >
              {field.value}
            </Typography>
          </div>
        ))}
        {hasSimilar && canDecide ? (
          <Typography variant="body2" color="text.secondary">
            Adding to an existing ticket sends the description as a comment.
          </Typography>
        ) : null}
        {canDecide ? (
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {action.similar_tickets.map((ticket) => (
              <Button
                key={ticket.id}
                size="small"
                variant="contained"
                disabled={isDeciding}
                onClick={() =>
                  onDecide({ decision: "add_to_existing", ticket_id: ticket.id })
                }
              >
                Add to #{ticket.id}
              </Button>
            ))}
            <Button
              size="small"
              variant={hasSimilar ? "outlined" : "contained"}
              disabled={isDeciding}
              onClick={() => onDecide({ decision: "confirm" })}
            >
              {action.confirm_label}
            </Button>
            <Button
              size="small"
              disabled={isDeciding}
              onClick={() => onDecide({ decision: "cancel" })}
            >
              No, don&apos;t
            </Button>
          </Stack>
        ) : null}
        {outcome ? (
          <div>
            <Chip
              size="small"
              label={outcome}
              color={action.status === "done" ? "success" : "default"}
            />
          </div>
        ) : null}
      </Stack>
    </Box>
  );
}
