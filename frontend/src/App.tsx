import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { TopNav } from "./components/TopNav";
import { LaunchPage } from "./pages/LaunchPage";
import { AnalysisPage } from "./pages/AnalysisPage";
import { StatutePage } from "./pages/StatutePage";
import { HistoryPage } from "./pages/HistoryPage";

export function App() {
  return (
    <BrowserRouter>
      <div className="min-h-screen bg-ground text-ink flex flex-col overflow-x-clip">
        <TopNav />
        <main className="flex-1 min-w-0">
          <Routes>
            <Route path="/" element={<LaunchPage />} />
            <Route path="/analysis/:analysisId" element={<AnalysisPage />} />
            <Route path="/statute" element={<StatutePage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  );
}
