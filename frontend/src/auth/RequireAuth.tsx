import Box from "@mui/material/Box";
import { Navigate, Outlet, useLocation } from "react-router-dom";

import { ErrorAlert } from "../components/common/ErrorAlert";
import { LoadingState } from "../components/common/LoadingState";
import { useAuth } from "./AuthContext";

/** Shows the page to logged-in users and sends everyone else to the login page. */
export function RequireAuth() {
  const { user, isRestoring, restoreError } = useAuth();
  const location = useLocation();

  if (user) {
    return <Outlet />;
  }

  if (isRestoring) {
    return (
      <Box sx={{ p: 4 }}>
        <LoadingState variant="detail" />
      </Box>
    );
  }

  if (restoreError) {
    return (
      <Box sx={{ p: 4 }}>
        <ErrorAlert message={restoreError} onRetry={() => window.location.reload()} />
      </Box>
    );
  }

  return (
    <Navigate
      to="/login"
      replace
      state={{ from: `${location.pathname}${location.search}` }}
    />
  );
}
