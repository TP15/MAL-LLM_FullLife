import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SettingsProvider } from "@/hooks/useSettings";
import { AccessGate } from "@/components/layout/AccessGate";
import RunsPage from "@/pages/RunsPage";
import WorkspacePage from "@/pages/WorkspacePage";
import LcoPage from "@/pages/LcoPage";
import ClassicPage from "@/pages/ClassicPage";
import EvalPage from "@/pages/EvalPage";
import EvalNewPage from "@/pages/EvalNewPage";
import EvalExperimentPage from "@/pages/EvalExperimentPage";
import PromptsPage from "@/pages/PromptsPage";
import DocsPage from "@/pages/DocsPage";
import ServerSettingsPage from "@/pages/ServerSettingsPage";
import NotFound from "@/pages/NotFound";
import { ApiError } from "@/lib/api";
import { useTheme } from "@/lib/theme";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
    },
  },
});

export default function App() {
  const { theme } = useTheme();
  return (
    <QueryClientProvider client={queryClient}>
      <AccessGate>
      <SettingsProvider>
        <TooltipProvider delayDuration={200}>
          <Toaster theme={theme} richColors closeButton position="bottom-right" />
          <BrowserRouter>
            <Routes>
              <Route path="/" element={<RunsPage />} />
              <Route path="/eval" element={<EvalPage />} />
              <Route path="/eval/new" element={<EvalNewPage />} />
              <Route path="/eval/:experimentId" element={<EvalExperimentPage />} />
              <Route path="/prompts" element={<PromptsPage />} />
              <Route path="/docs" element={<DocsPage />} />
              <Route path="/settings" element={<ServerSettingsPage />} />
              <Route path="/classic" element={<ClassicPage />} />
              <Route path="/runs/:runId" element={<Navigate to="dsl" replace />} />
              <Route path="/runs/:runId/lco" element={<LcoPage />} />
              <Route path="/runs/:runId/:stage" element={<WorkspacePage />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </BrowserRouter>
        </TooltipProvider>
      </SettingsProvider>
      </AccessGate>
    </QueryClientProvider>
  );
}
