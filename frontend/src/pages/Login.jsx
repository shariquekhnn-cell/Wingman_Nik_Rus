import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { toast } from "sonner";
import { ExternalLink, ArrowRight } from "lucide-react";

const BG_URL = "https://static.prod-images.emergentagent.com/jobs/3d4f6cb9-9944-4604-817a-0985f00e13f5/images/745ddb7c96739fccb43d01125a9685be72c1477136c1d0927e46e168a93a4678.png";

export default function Login() {
  const { yandexLogin } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [appPassword, setAppPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const rightPaneRef = useRef(null);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await yandexLogin(email, appPassword);
      toast.success(`Signed in as ${email}`);
      nav("/");
    } catch (err) {
      toast.error(err.response?.data?.detail || "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  // Cursor spotlight on the right pane
  useEffect(() => {
    const el = rightPaneRef.current;
    if (!el) return;
    const onMove = (ev) => {
      const rect = el.getBoundingClientRect();
      const x = ((ev.clientX - rect.left) / rect.width) * 100;
      const y = ((ev.clientY - rect.top) / rect.height) * 100;
      el.style.setProperty("--spot-x", `${x}%`);
      el.style.setProperty("--spot-y", `${y}%`);
    };
    el.addEventListener("mousemove", onMove);
    return () => el.removeEventListener("mousemove", onMove);
  }, []);

  // Staggered logo letters
  const logo = "WingMan".split("");

  return (
    <div className="min-h-screen grid grid-cols-1 lg:grid-cols-2 bg-[--bg-primary] overflow-hidden" data-testid="login-page">
      {/* LEFT — form pane (with subtle animated grid + blobs so it's never empty) */}
      <div className="relative flex items-center justify-center px-8 py-12">
        {/* animated grid background */}
        <div className="wm-grid absolute inset-0 pointer-events-none" aria-hidden="true" />
        {/* accent blobs in brand color */}
        <div
          className="wm-blob wm-blob-1"
          aria-hidden="true"
          style={{
            width: 320, height: 320,
            top: "-80px", left: "-120px",
            background: "var(--accent-primary)",
            opacity: 0.18,
          }}
        />
        <div
          className="wm-blob wm-blob-2"
          aria-hidden="true"
          style={{
            width: 260, height: 260,
            bottom: "-80px", right: "-100px",
            background: "var(--accent-primary)",
            opacity: 0.12,
          }}
        />

        <div className="w-full max-w-md relative z-10">
          {/* Logo with staggered letter fade-up + bobbing dot */}
          <div className="mb-10">
            <h1 className="font-display text-5xl md:text-6xl flex" aria-label="WingMan.">
              {logo.map((ch, i) => (
                <span
                  key={`${i}-${ch}`}
                  className="wm-fade-up inline-block"
                  style={{ animationDelay: `${i * 45}ms` }}
                >
                  {ch}
                </span>
              ))}
              <span
                className="wm-fade-up wm-dot inline-block"
                style={{ animationDelay: `${logo.length * 45}ms`, color: "var(--accent-primary)" }}
                aria-hidden="true"
              >
                .
              </span>
            </h1>
          </div>

          <form
            onSubmit={submit}
            className="space-y-5 wm-fade-up-soft"
            style={{ animationDelay: "260ms" }}
          >
            <div>
              <label className="label-cap block mb-2">Yandex email</label>
              <div className="wm-input-wrap">
                <input
                  data-testid="login-email-input"
                  type="email" required value={email} autoFocus
                  onChange={(e) => setEmail(e.target.value)}
                  className="input-swiss" placeholder="you@yandex.com"
                />
              </div>
            </div>

            <div>
              <label className="label-cap block mb-2">App password</label>
              <div className="wm-input-wrap">
                <input
                  data-testid="login-password-input"
                  type="password" required value={appPassword}
                  onChange={(e) => setAppPassword(e.target.value)}
                  className="input-swiss" placeholder="••••••••••••••••"
                />
              </div>
              <a
                href="https://id.yandex.com/security/app-passwords"
                target="_blank" rel="noreferrer"
                className="wm-arrow-parent text-xs text-[--accent-primary] underline-offset-4 hover:underline inline-flex items-center gap-1 mt-2"
              >
                Generate Yandex App Password
                <ExternalLink size={11} className="wm-arrow" />
              </a>
            </div>

            <button
              data-testid="login-submit-button"
              disabled={busy}
              className={`btn-primary wm-nudge w-full inline-flex items-center justify-center gap-2 ${busy ? "wm-shimmer" : ""}`}
            >
              <span>{busy ? "Authenticating with Yandex…" : "Sign in"}</span>
              {!busy && <ArrowRight size={16} className="wm-arrow" />}
            </button>
          </form>

          <div
            className="mt-8 text-xs text-[--text-tertiary] leading-relaxed wm-fade-up-soft"
            style={{ animationDelay: "440ms" }}
          >
            Your app password is encrypted on this device.
          </div>
        </div>
      </div>

      {/* RIGHT — image pane with Ken Burns + cursor spotlight */}
      <div
        ref={rightPaneRef}
        className="hidden lg:block relative overflow-hidden"
      >
        <img src={BG_URL} alt="" className="wm-ken absolute inset-0 w-full h-full object-cover" />
        <div className="absolute inset-0 bg-black/10" />
        <div className="wm-spotlight" aria-hidden="true" />
      </div>
    </div>
  );
}
