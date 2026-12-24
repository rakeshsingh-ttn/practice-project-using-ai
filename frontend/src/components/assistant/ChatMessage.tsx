import Box from "@mui/material/Box";
import Link from "@mui/material/Link";
import Paper from "@mui/material/Paper";
import Typography from "@mui/material/Typography";
import type { ReactNode } from "react";
import { Link as RouterLink } from "react-router-dom";

import type { AssistantMessage, DecisionPayload } from "../../types";
import { ActionCard } from "./ActionCard";

interface ChatMessageProps {
  message: Pick<AssistantMessage, "role" | "text"> & Partial<AssistantMessage>;
  isLast?: boolean;
  isDeciding?: boolean;
  onDecide?: (actionId: number, payload: DecisionPayload) => void;
}

const TRACE_LABELS: Record<string, string> = {
  knowledge: "Documents",
  tickets: "Tickets",
  details: "Details",
  action: "Change",
  check: "Check",
  error: "Problem",
};

/**
 * Answers are shown as plain text on purpose. A manipulated answer cannot add links,
 * images or HTML to the page. Only ticket numbers become links, inside this app.
 */
function withTicketLinks(text: string): ReactNode[] {
  return text.split(/(#\d+)/).map((part, index) =>
    /^#\d+$/.test(part) ? (
      <Link key={index} component={RouterLink} to={`/tickets/${part.slice(1)}`}>
        {part}
      </Link>
    ) : (
      part
    ),
  );
}

function Details({ summary, children }: { summary: string; children: ReactNode }) {
  return (
    <Box component="details" sx={{ mt: 1, "& summary": { cursor: "pointer" } }}>
      <Typography variant="caption" component="summary" color="text.secondary">
        {summary}
      </Typography>
      {children}
    </Box>
  );
}

export function ChatMessage({
  message,
  isLast = false,
  isDeciding = false,
  onDecide,
}: ChatMessageProps) {
  const isUser = message.role === "user";
  const { action, sources = [], trace = [] } = message;

  return (
    <Paper
      variant="outlined"
      component="article"
      aria-label={isUser ? "Your message" : "Assistant's answer"}
      sx={{
        p: 2,
        maxWidth: { xs: "95%", md: "80%" },
        alignSelf: isUser ? "flex-end" : "flex-start",
        bgcolor: isUser ? "action.hover" : "background.paper",
      }}
    >
      <Typography sx={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
        {isUser ? message.text : withTicketLinks(message.text)}
      </Typography>

      {action ? (
        <ActionCard
          action={action}
          canDecide={isLast && action.status === "pending"}
          isDeciding={isDeciding}
          onDecide={(payload) => onDecide?.(action.id, payload)}
        />
      ) : null}

      {sources.map((source) => (
        <Details
          key={source.number}
          summary={`Source [${source.number}]: ${source.heading} (${source.document})`}
        >
          <Typography variant="body2" sx={{ whiteSpace: "pre-wrap", mt: 0.5 }}>
            {source.text}
          </Typography>
        </Details>
      ))}

      {trace.length > 0 ? (
        <Details summary="How I got this answer">
          <Box component="ol" sx={{ my: 0.5, pl: 3 }}>
            {trace.map((entry, index) => (
              <Typography key={index} component="li" variant="body2">
                <strong>{TRACE_LABELS[entry.kind] ?? entry.kind}:</strong> {entry.text}
              </Typography>
            ))}
          </Box>
        </Details>
      ) : null}
    </Paper>
  );
}
