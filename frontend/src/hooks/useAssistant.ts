import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import {
  decideAction,
  getAssistantStatus,
  getConversation,
  listConversations,
  sendMessage,
} from "../api/assistant";
import type { AssistantAnswer, DecisionPayload, MessagePayload } from "../types";
import { ticketKeys } from "./useTickets";

export const assistantKeys = {
  all: ["assistant"] as const,
  conversations: () => [...assistantKeys.all, "conversations"] as const,
  conversation: (id: number) => [...assistantKeys.all, "conversation", id] as const,
  status: () => [...assistantKeys.all, "status"] as const,
};

export function useConversations() {
  return useQuery({
    queryKey: assistantKeys.conversations(),
    queryFn: listConversations,
  });
}

export function useConversation(id: number | undefined) {
  return useQuery({
    queryKey: assistantKeys.conversation(id ?? 0),
    queryFn: () => getConversation(id ?? 0),
    enabled: id !== undefined,
  });
}

export function useAssistantStatus() {
  return useQuery({
    queryKey: assistantKeys.status(),
    queryFn: getAssistantStatus,
    refetchInterval: 60_000,
  });
}

/** Load the answered conversation before the request counts as finished. */
async function refresh(queryClient: QueryClient, answer: AssistantAnswer) {
  const id = answer.conversation_id;
  void queryClient.invalidateQueries({ queryKey: assistantKeys.conversations() });
  // If this fails, the conversation shows the error itself, with a retry button.
  await queryClient.prefetchQuery({
    queryKey: assistantKeys.conversation(id),
    queryFn: () => getConversation(id),
  });
}

/** A failed request may still have saved something, so show what is really there. */
function reload(queryClient: QueryClient) {
  void queryClient.invalidateQueries({ queryKey: assistantKeys.all });
  void queryClient.invalidateQueries({ queryKey: ticketKeys.all });
}

export function useSendMessage() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (payload: MessagePayload) => sendMessage(payload),
    onSuccess: (answer) => {
      // A typed "yes" can change a ticket too.
      void queryClient.invalidateQueries({ queryKey: ticketKeys.all });
      return refresh(queryClient, answer);
    },
    onError: () => reload(queryClient),
  });
}

export function useDecideAction() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ actionId, ...payload }: DecisionPayload & { actionId: number }) =>
      decideAction(actionId, payload),
    onSuccess: (answer) => {
      void queryClient.invalidateQueries({ queryKey: ticketKeys.all });
      return refresh(queryClient, answer);
    },
    onError: () => reload(queryClient),
  });
}
