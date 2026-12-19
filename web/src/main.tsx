import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Link, createBrowserRouter, RouterProvider } from "react-router-dom";
import "@jet/ui/style.css";
import "./coding.css";
import { SshWorkspace } from "./ssh-workspace";

const client = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 5000, refetchOnWindowFocus: false },
  },
});

const router = createBrowserRouter(
  [
    { path: "/", element: <SshWorkspace restoreSelection /> },
    { path: "/threads/:targetId/:nativeId", element: <SshWorkspace /> },
    { path: "/connections", element: <SshWorkspace /> },
    { path: "*", element: <Link to="/">Open Jet</Link> },
  ],
  { basename: import.meta.env.BASE_URL },
);

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <RouterProvider router={router} />
  </QueryClientProvider>,
);
