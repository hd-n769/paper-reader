import { useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { api } from "./api";
import Library from "./pages/Library";
import Reader from "./pages/Reader";
import SettingsModal from "./components/SettingsModal";
import type { Settings } from "./types";

export default function App() {
  const [settings, setSettings] = useState<Settings | null>(null);
  const [open, setOpen] = useState(false);

  const refresh = () => api.settings().then(setSettings).catch(() => undefined);

  useEffect(() => {
    refresh();
  }, []);

  return (
    <BrowserRouter>
      <Routes>
        <Route
          path="/"
          element={<Library settings={settings} onSettings={() => setOpen(true)} />}
        />
        <Route
          path="/paper/:id"
          element={
            <Reader
              settings={settings}
              onSettings={() => setOpen(true)}
              onSettingsChange={setSettings}
            />
          }
        />
      </Routes>
      <SettingsModal
        open={open}
        settings={settings}
        onClose={() => setOpen(false)}
        onSaved={(s) => setSettings(s)}
      />
    </BrowserRouter>
  );
}
