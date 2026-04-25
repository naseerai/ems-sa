import { useState } from "react";
import { useNavigate, Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { formatErr } from "../lib/api";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Label } from "../components/ui/label";
import { toast } from "sonner";

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const [identifier, setIdentifier] = useState("admin@example.com");
  const [password, setPassword] = useState("admin123");
  const [loading, setLoading] = useState(false);

  if (user) return <Navigate to={user.role === "admin" ? "/admin" : "/employee"} replace />;

  const submit = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const u = await login(identifier, password);
      toast.success(`Welcome, ${u.name}`);
      navigate(u.role === "admin" ? "/admin" : "/employee");
    } catch (err) {
      toast.error(formatErr(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen grid lg:grid-cols-2" data-testid="login-page">
      {/* Left: form */}
      <div className="flex flex-col justify-between p-8 lg:p-12 bg-white">
        <div>
          <div className="eyebrow" data-testid="login-brand">SANJU ANIMATIONS IT SOLUTIONS</div>
          <div className="text-xs text-zinc-500 mt-1">Human Resource Module</div>
        </div>

        <div className="max-w-md w-full mx-auto">
          <div className="eyebrow mb-3">01 / Access</div>
          <h1 className="rule-text text-5xl md:text-6xl mb-2">Sign in.</h1>
          <p className="text-sm text-zinc-500 mb-10 leading-relaxed max-w-sm">
            Authorized personnel only. Use your company credentials to access the Employee Management System.
          </p>

          <form onSubmit={submit} className="space-y-6">
            <div className="space-y-2">
              <Label className="eyebrow" htmlFor="identifier">Email / Username</Label>
              <Input
                id="identifier"
                data-testid="login-identifier-input"
                value={identifier}
                onChange={(e) => setIdentifier(e.target.value)}
                required
                className="rounded-none border-zinc-300 h-12"
              />
            </div>
            <div className="space-y-2">
              <Label className="eyebrow" htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                data-testid="login-password-input"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="rounded-none border-zinc-300 h-12"
              />
            </div>
            <Button
              type="submit"
              disabled={loading}
              data-testid="login-submit-btn"
              className="w-full h-12 rounded-none klein-btn font-bold uppercase tracking-[0.2em] text-xs"
            >
              {loading ? "Authenticating..." : "Enter System →"}
            </Button>
          </form>

          <div className="mt-10 pt-6 border-t border-zinc-200 text-xs text-zinc-500 leading-relaxed">
            <span className="eyebrow block mb-2 text-zinc-400">Default Admin</span>
            admin@example.com / admin123
          </div>
        </div>

        <div className="eyebrow text-zinc-400">© {new Date().getFullYear()} · SANJU ANIMATIONS IT SOLUTIONS · v1.1</div>
      </div>

      {/* Right: visual */}
      <div className="hidden lg:block relative bg-zinc-950">
        <img
          src="https://images.pexels.com/photos/12954769/pexels-photo-12954769.jpeg?auto=compress&cs=tinysrgb&dpr=2&h=650&w=940"
          alt=""
          className="absolute inset-0 w-full h-full object-cover opacity-50"
        />
        <div className="absolute inset-0 bg-gradient-to-br from-[#EA580C]/60 via-zinc-950/40 to-zinc-950/80"></div>
        <div className="absolute inset-0 grid-lines opacity-20"></div>
        <div className="relative h-full flex flex-col justify-between p-12 text-zinc-50">
          <div className="eyebrow text-zinc-300">System · 2026</div>
          <div>
            <div className="rule-text text-7xl mb-6">Measure.<br/>Manage.<br/>Move.</div>
            <p className="max-w-sm text-sm text-zinc-300 leading-relaxed">
              A unified console for attendance, payroll, and reimbursements — engineered for operational precision.
            </p>
          </div>
          <div className="flex items-center gap-6 text-xs eyebrow text-zinc-300">
            <span>Attendance</span>
            <span className="w-1 h-1 bg-zinc-400"></span>
            <span>Payroll</span>
            <span className="w-1 h-1 bg-zinc-400"></span>
            <span>Reimbursements</span>
          </div>
        </div>
      </div>
    </div>
  );
}
