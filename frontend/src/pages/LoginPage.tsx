import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Navigate, useLocation } from "react-router-dom";

import { getErrorMessage } from "../api/errors";
import { useAuth } from "../auth/AuthContext";
import { loginFormSchema, type LoginFormValues } from "../schemas/loginForm";

export function LoginPage() {
  const { user, login } = useAuth();
  const location = useLocation();
  const [apiError, setApiError] = useState<string | null>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginFormValues>({
    resolver: zodResolver(loginFormSchema),
    defaultValues: { email: "", password: "" },
  });

  if (user) {
    const from = (location.state as { from?: string } | null)?.from;
    return <Navigate to={from ?? "/"} replace />;
  }

  const onSubmit = handleSubmit(async ({ email, password }) => {
    setApiError(null);
    try {
      await login(email, password);
    } catch (error) {
      setApiError(getErrorMessage(error));
    }
  });

  return (
    <Box
      component="main"
      sx={{
        minHeight: "100vh",
        display: "grid",
        placeItems: "center",
        bgcolor: "background.default",
        p: 2,
      }}
    >
      <Paper variant="outlined" sx={{ p: 4, width: "100%", maxWidth: 400 }}>
        <Stack component="form" noValidate spacing={2.5} onSubmit={onSubmit}>
          <Typography variant="h5" component="h1">
            Log in to Support Tickets
          </Typography>
          {apiError ? <Alert severity="error">{apiError}</Alert> : null}
          <TextField
            label="Email"
            type="email"
            autoComplete="username"
            autoFocus
            error={Boolean(errors.email)}
            helperText={errors.email?.message}
            {...register("email")}
          />
          <TextField
            label="Password"
            type="password"
            autoComplete="current-password"
            error={Boolean(errors.password)}
            helperText={errors.password?.message}
            {...register("password")}
          />
          <Button type="submit" variant="contained" disabled={isSubmitting}>
            {isSubmitting ? "Logging in…" : "Log in"}
          </Button>
        </Stack>
      </Paper>
    </Box>
  );
}
