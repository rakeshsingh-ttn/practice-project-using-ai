import { apiClient } from "./client";
import type {
  AssistantAnswer,
  AssistantStatus,
  Conversation,
  ConversationDetail,
  DecisionPayload,
  MessagePayload,
} from "../types";

export async function listConversations(): Promise<Conversation[]> {
  const response = await apiClient.get<Conversation[]>("/assistant/conversations");
  return response.data;
}

export async function getConversation(id: number): Promise<ConversationDetail> {
  const response = await apiClient.get<ConversationDetail>(
    `/assistant/conversations/${id}`,
  );
  return response.data;
}

export async function sendMessage(payload: MessagePayload): Promise<AssistantAnswer> {
  const response = await apiClient.post<AssistantAnswer>(
    "/assistant/messages",
    payload,
  );
  return response.data;
}

export async function decideAction(
  actionId: number,
  payload: DecisionPayload,
): Promise<AssistantAnswer> {
  const response = await apiClient.post<AssistantAnswer>(
    `/assistant/actions/${actionId}/decision`,
    payload,
  );
  return response.data;
}

export async function getAssistantStatus(): Promise<AssistantStatus> {
  const response = await apiClient.get<AssistantStatus>("/assistant/status");
  return response.data;
}
