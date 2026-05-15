import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { toast } from "sonner";

const BG_URL = "https://static.prod-images.emergentagent.com/jobs/3d4f6cb9-9944-4604-817a-0985f00e13f5/images/745ddb7c96739fccb43d01125a9685be72c1477136c1d0927e46e168a93a4678.png";

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await login(email, password);
      toast.success("Welcome back");
      nav("/");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Login failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen grid grid-cols-1 lg:grid-cols-2 bg-white" data-testid="login-page">
      <div className="flex items-center justify-center px-8 py-12">
        <div className="w-full max-w-md">
          <div className="mb-12">
            <div className="label-cap mb-3">Yandex Mail Intelligence</div>
            <h1 className="font-display text-4xl md:text-5xl text-[--text-primary]">Sign in.</h1>
            <p className="text-sm text-[--text-secondary] mt-3 leading-relaxed">
              Parse your mailbox. Learn your style. Draft replies that sound like you.
            </p>
          </div>
          <form onSubmit={submit} className="space-y-5">
            <div>
              <label className="label-cap block mb-2">Email</label>
              <input
                data-testid="login-email-input"
                type="email" required value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="input-swiss" placeholder="you@yandex.com"
              />
            </div>
            <div>
              <label className="label-cap block mb-2">Password</label>
              <input
                data-testid="login-password-input"
                type="password" required value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="input-swiss" placeholder="••••••••"
              />
            </div>
            <button data-testid="login-submit-button" disabled={busy} className="btn-primary w-full">
              {busy ? "Signing in…" : "Sign in →"}
            </button>
          </form>
          <div className="mt-8 text-sm text-[--text-secondary]">
            New here?{" "}
            <Link to="/register" data-testid="link-to-register" className="text-[--accent-primary] font-semibold underline-offset-4 hover:underline">
              Create an account
            </Link>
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
