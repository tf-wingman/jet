import "./bootstrap";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Link, createBrowserRouter, RouterProvider } from "react-router-dom";
import "@jet/ui/style.css";
import "./coding.css";
import { Workspace } from "./workspace";
import { lazy, Suspense } from "react";

const Tools = lazy(() => import("./tools"));
const TerminalRoute = lazy(async () => ({
  default: (await import("./terminal")).TerminalRoute,
}));

const client = new QueryClient({
  defaultOptions: {
    queries: { retry: false, staleTime: 5000, refetchOnWindowFocus: false },
  },
});

const router = createBrowserRouter(
  [
    { path: "/", element: <Workspace restoreSelection /> },
    { path: "/threads/:targetId/:nativeId", element: <Workspace /> },
    { path: "/connections", element: <Workspace /> },
    { path: "/tools", element: <Workspace tools /> },
    {
      path: "/panels/terminal/:targetId/:nativeId",
      element: (
        <main className="coding-app">
          <Suspense>
            <TerminalRoute />
          </Suspense>
        </main>
      ),
    },
    {
      path: "/panels/tools",
      element: (
        <main className="coding-app">
          <Suspense>
            <Tools />
          </Suspense>
        </main>
      ),
    },
    { path: "*", element: <Link to="/">Open Jet</Link> },
  ],
  { basename: import.meta.env.BASE_URL },
);

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <RouterProvider router={router} />
  </QueryClientProvider>,
);
