import { useEffect, useState } from "react";
import { Download, Share } from "lucide-react";

interface InstallPrompt extends Event {
  prompt(): Promise<unknown>;
}

function isAppleSafari() {
  const { userAgent, maxTouchPoints } = navigator;
  const ios =
    /iPhone|iPad|iPod/.test(userAgent) ||
    (/Macintosh/.test(userAgent) && maxTouchPoints > 1);
  return ios && /Version\/.+Safari\//.test(userAgent);
}

export function InstallApp() {
  const [prompt, setPrompt] = useState<InstallPrompt>();
  const [installed, setInstalled] = useState(
    () =>
      window.matchMedia("(display-mode: standalone)").matches ||
      ("standalone" in navigator && navigator.standalone === true),
  );

  useEffect(() => {
    function ready(event: Event) {
      event.preventDefault();
      setPrompt(event as InstallPrompt);
    }
    function installed() {
      setPrompt(undefined);
      setInstalled(true);
    }
    window.addEventListener("beforeinstallprompt", ready);
    window.addEventListener("appinstalled", installed);
    return () => {
      window.removeEventListener("beforeinstallprompt", ready);
      window.removeEventListener("appinstalled", installed);
    };
  }, []);

  if (installed) return null;
  if (!prompt) {
    return isAppleSafari() ? (
      <p className="install-tip">
        <Share size={16} /> Tap Share → Add to Home Screen
      </p>
    ) : null;
  }

  return (
    <button
      className="install"
      onClick={() => {
        setPrompt(undefined);
        void prompt.prompt();
      }}
    >
      <Download size={17} /> Install App
    </button>
  );
}
