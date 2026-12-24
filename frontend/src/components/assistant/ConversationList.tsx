import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemText from "@mui/material/ListItemText";
import Typography from "@mui/material/Typography";
import { Link as RouterLink } from "react-router-dom";

import type { Conversation } from "../../types";
import { formatDate } from "../../utils/formatDate";

interface ConversationListProps {
  conversations: Conversation[];
  selectedId?: number;
}

export function ConversationList({ conversations, selectedId }: ConversationListProps) {
  if (conversations.length === 0) {
    return (
      <Typography variant="body2" color="text.secondary" sx={{ p: 2 }}>
        Your conversations appear here.
      </Typography>
    );
  }

  return (
    <List component="nav" aria-label="Conversations" dense>
      {conversations.map((conversation) => (
        <ListItemButton
          key={conversation.id}
          component={RouterLink}
          to={`/assistant/${conversation.id}`}
          selected={conversation.id === selectedId}
        >
          <ListItemText
            primary={conversation.title}
            secondary={formatDate(conversation.updated_at)}
            slotProps={{ primary: { noWrap: true } }}
          />
        </ListItemButton>
      ))}
    </List>
  );
}
