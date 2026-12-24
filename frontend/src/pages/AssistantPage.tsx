import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useEffect, useRef, useState } from "react";
import {
  Link as RouterLink,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";

import { getErrorMessage } from "../api/errors";
import { AssistantStatusAlert } from "../components/assistant/AssistantStatusAlert";
import { ChatMessage } from "../components/assistant/ChatMessage";
import { ConversationList } from "../components/assistant/ConversationList";
import { MessageInput } from "../components/assistant/MessageInput";
import { ErrorAlert } from "../components/common/ErrorAlert";
import { LoadingState } from "../components/common/LoadingState";
import { PageHeader } from "../components/common/PageHeader";
import {
  useAssistantStatus,
  useConversation,
  useConversations,
  useDecideAction,
  useSendMessage,
} from "../hooks/useAssistant";
import type { AssistantMessage, DecisionPayload } from "../types";

/** A change that could not be sent is offered again. Only its latest card is shown. */
function withLatestCards(messages: AssistantMessage[]): AssistantMessage[] {
  const latest = new Map(messages.map((message) => [message.action?.id, message.id]));
  return messages.map((message) =>
    latest.get(message.action?.id) === message.id
      ? message
      : { ...message, action: null },
  );
}

const EXAMPLES = [
  "What is your SLA policy?",
  "What is the status of my tickets?",
  "I want to report a problem",
];

export function AssistantPage() {
  const { id } = useParams();
  const conversationId = id ? Number.parseInt(id, 10) : undefined;
  const navigate = useNavigate();
  const location = useLocation();
  const conversations = useConversations();
  const status = useAssistantStatus();
  // The key gives every conversation its own input and pending message. A new one keeps
  // its key, and so its input, when the first answer gives it a number.
  const [begun, setBegun] = useState({ id: "", key: "" });
  const chatKey = id === undefined ? location.key : id === begun.id ? begun.key : id;

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        // The window without the top bar (64 px) and the padding of the page (48 px).
        height: { md: "calc(100vh - 112px)" },
      }}
    >
      <PageHeader
        title="Assistant"
        actions={
          <Button component={RouterLink} to="/assistant" variant="outlined">
            New conversation
          </Button>
        }
      />
      {status.data ? <AssistantStatusAlert status={status.data} /> : null}
      <Box
        sx={{
          display: "flex",
          flexDirection: { xs: "column-reverse", md: "row" },
          gap: 2,
          flexGrow: 1,
          minHeight: { md: 0 },
        }}
      >
        <Paper
          variant="outlined"
          sx={{ width: { md: 260 }, flexShrink: 0, overflowY: "auto" }}
        >
          <ConversationList
            conversations={conversations.data ?? []}
            selectedId={conversationId}
          />
        </Paper>
        <Chat
          key={chatKey}
          conversationId={conversationId}
          onBegin={(newId) => {
            setBegun({ id: String(newId), key: chatKey });
            navigate(`/assistant/${newId}`, { replace: true });
          }}
        />
      </Box>
    </Box>
  );
}

interface ChatProps {
  conversationId?: number;
  /** Gets the number that a new conversation has after its first answer. */
  onBegin: (conversationId: number) => void;
}

function Chat({ conversationId, onBegin }: ChatProps) {
  const conversation = useConversation(conversationId);
  const sendMutation = useSendMessage();
  const decideMutation = useDecideAction();
  const logRef = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);

  const messages = conversation.data?.messages ?? [];
  const isWorking = sendMutation.isPending || decideMutation.isPending;
  const error = sendMutation.error ?? decideMutation.error;

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages.length, isWorking]);

  const handleDecide = (actionId: number, payload: DecisionPayload) => {
    sendMutation.reset();
    decideMutation.mutate({ actionId, ...payload });
    // A clicked button disappears, so keyboard users need another place to go on.
    logRef.current?.focus();
  };

  const handleSend = async (text: string) => {
    decideMutation.reset();
    const answer = await sendMutation.mutateAsync({
      text,
      conversation_id: conversationId,
    });
    // Without the log, the user has gone to another page and should stay there.
    if (conversationId === undefined && logRef.current) {
      onBegin(answer.conversation_id);
    }
  };

  return (
    <Paper
      variant="outlined"
      sx={{ flexGrow: 1, minWidth: 0, display: "flex", flexDirection: "column" }}
    >
      <Stack
        ref={logRef}
        tabIndex={-1}
        spacing={1.5}
        sx={{ flexGrow: 1, overflowY: "auto", p: 2 }}
        role="log"
        aria-label="Messages"
      >
        {conversation.isLoading ? <LoadingState /> : null}
        {conversation.isError ? (
          <ErrorAlert
            message={getErrorMessage(conversation.error)}
            onRetry={() => void conversation.refetch()}
          />
        ) : null}
        {conversationId === undefined && !isWorking ? (
          <Stack spacing={1} alignItems="flex-start">
            <Typography>
              Hello! I can answer questions about support, look up your tickets and
              prepare changes. Nothing is changed before you confirm it.
            </Typography>
            {EXAMPLES.map((example) => (
              <Button
                key={example}
                size="small"
                variant="outlined"
                onClick={() => {
                  logRef.current?.focus();
                  void handleSend(example).catch(() => undefined);
                }}
              >
                {example}
              </Button>
            ))}
          </Stack>
        ) : null}
        {withLatestCards(messages).map((message, index) => (
          <ChatMessage
            key={message.id}
            message={message}
            isLast={index === messages.length - 1 && !sendMutation.isPending}
            isDeciding={isWorking}
            onDecide={handleDecide}
          />
        ))}
        {sendMutation.isPending ? (
          <ChatMessage message={{ role: "user", text: sendMutation.variables.text }} />
        ) : null}
        {isWorking ? (
          <Typography color="text.secondary" role="status">
            Working on it…
          </Typography>
        ) : null}
        <div ref={endRef} />
      </Stack>
      <Box sx={{ p: 2, borderTop: 1, borderColor: "divider" }}>
        {error ? <ErrorAlert message={getErrorMessage(error)} /> : null}
        <MessageInput isSending={isWorking} onSend={handleSend} />
      </Box>
    </Paper>
  );
}
