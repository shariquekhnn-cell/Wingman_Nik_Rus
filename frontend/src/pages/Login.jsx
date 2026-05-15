import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { toast } from "sonner";
import { ExternalLink } from "lucide-react";

const BG_URL = "https://static.prod-images.emergentagent.com/jobs/3d4f6cb9-9944-4604-817a-0985f00e13f5/images/745ddb7c96739fccb43d01125a9685be72c1477136c1d0927e46e168a93a4678.png";

export default function Login() {
  const { yandexLogin } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [appPassword, setAppPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await yandexLogin(email, appPassword);
      toast.success(`Signed in as ${email}`);
      nav("/");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen grid grid-cols-1 lg:grid-cols-2 bg-white" data-testid="login-page">
      <div className="flex items-center justify-center px-8 py-12">
        <div className="w-full max-w-md">
          <div className="mb-10">
            <div className="label-cap mb-3">Yandex Mail Intelligence</div>
            <h1 className="font-display text-4xl md:text-5xl">Sign in.</h1>
            <p className="text-sm text-[--text-secondary] mt-3 leading-relaxed">
              Use your Yandex email + an App Password. We authenticate directly against Yandex — nothing else to set up.
            </p>
          </div>
          <form onSubmit={submit} className="space-y-5">
            <div>
              <label className="label-cap block mb-2">Yandex email</label>
              <input
                data-testid="login-email-input"
                type="email" required value={email} autoFocus
                onChange={(e) => setEmail(e.target.value)}
                className="input-swiss" placeholder="you@yandex.com"
              />
            </div>
            <div>
              <label className="label-cap block mb-2">App password</label>
              <input
                data-testid="login-password-input"
                type="password" required value={appPassword}
                onChange={(e) => setAppPassword(e.target.value)}
                className="input-swiss" placeholder="••••••••••••••••"
              />
              <a href="https://id.yandex.com/security/app-passwords" target="_blank" rel="noreferrer" className="text-xs text-[--accent-primary] underline-offset-4 hover:underline inline-flex items-center gap-1 mt-2">
                Generate Yandex App Password <ExternalLink size={11} />
              </a>
            </div>
            <button data-testid="login-submit-button" disabled={busy} className="btn-primary w-full">
              {busy ? "Authenticating with Yandex…" : "Sign in →"}
            </button>
          </form>
          <div className="mt-8 text-xs text-[--text-tertiary] leading-relaxed">
            Your app password is encrypted on this device. We never send mail — we only read your inbox/sent and write to your Yandex Drafts folder.
          </div>
        </div>
      </div>
      <div className="hidden lg:block relative">
        <img src={BG_URL} alt="" className="absolute inset-0 w-full h-full object-cover" />
        <div className="absolute inset-0 bg-black/10" />
        <div className="absolute bottom-10 left-10 right-10 text-white">
          <div className="label-cap text-white/80 mb-2">Control Room</div>
          <p className="font-display text-3xl leading-tight">
            Every email, parsed. Every reply, in your voice.
          </p>
        </div>
      </div>
    </div>
  );
}
