import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { useState, type FormEvent, type KeyboardEvent } from "react";

interface MessageInputProps {
  isSending: boolean;
  /** Rejects when sending failed, so the text is not lost. */
  onSend: (text: string) => Promise<void>;
}

const MAX_LENGTH = 4000;

export function MessageInput({ isSending, onSend }: MessageInputProps) {
  const [text, setText] = useState("");
  const canSend = !isSending && text.trim() !== "";

  const send = async () => {
    if (!canSend) {
      return;
    }
    setText("");
    try {
      await onSend(text.trim());
    } catch {
      setText((current) => current || text);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    void send();
  };

  const handleKeyDown = (event: KeyboardEvent) => {
    // While an input method composes a character, Enter only accepts it.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send();
    }
  };

  return (
    <Box
      component="form"
      onSubmit={handleSubmit}
      sx={{ display: "flex", gap: 1, alignItems: "flex-end" }}
    >
      <TextField
        label="Your message"
        placeholder="Enter sends, Shift+Enter starts a new line"
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={handleKeyDown}
        slotProps={{ htmlInput: { maxLength: MAX_LENGTH } }}
        multiline
        maxRows={6}
        fullWidth
        autoFocus
        size="small"
      />
      <Button type="submit" variant="contained" disabled={!canSend}>
        Send
      </Button>
    </Box>
  );
}
