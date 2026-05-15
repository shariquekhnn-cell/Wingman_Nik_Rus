import { useState } from "react";
import { useNavigate, Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { toast } from "sonner";

export default function Register() {
  const { register } = useAuth();
  const nav = useNavigate();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await register(email, password, name);
      toast.success("Account created");
      nav("/");
    } catch (e) {
      toast.error(e.response?.data?.detail || "Registration failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-white px-6" data-testid="register-page">
      <div className="w-full max-w-md">
        <div className="mb-10">
          <div className="label-cap mb-3">Create account</div>
          <h1 className="font-display text-4xl text-[--text-primary]">Get started.</h1>
        </div>
        <form onSubmit={submit} className="space-y-5">
          <div>
            <label className="label-cap block mb-2">Name</label>
            <input data-testid="register-name-input" required value={name} onChange={(e) => setName(e.target.value)} className="input-swiss" />
          </div>
          <div>
            <label className="label-cap block mb-2">Email</label>
            <input data-testid="register-email-input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} className="input-swiss" />
          </div>
          <div>
            <label className="label-cap block mb-2">Password</label>
            <input data-testid="register-password-input" type="password" required minLength={6} value={password} onChange={(e) => setPassword(e.target.value)} className="input-swiss" />
          </div>
          <button data-testid="register-submit-button" disabled={busy} className="btn-primary w-full">
            {busy ? "Creating…" : "Create account →"}
          </button>
        </form>
        <div className="mt-8 text-sm text-[--text-secondary]">
          Have an account?{" "}
          <Link to="/login" data-testid="link-to-login" className="text-[--accent-primary] font-semibold underline-offset-4 hover:underline">Sign in</Link>
        </div>
      </div>
    </div>
  );
}
