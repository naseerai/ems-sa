import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { LogOut, LayoutDashboard, Users, Receipt, Wallet, Clock, FileText, ClipboardList, CalendarCheck } from "lucide-react";

const BRAND = "SANJU ANIMATIONS IT SOLUTIONS";

const adminLinks = [
  { to: "/admin", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/admin/employees", label: "Employees", icon: Users },
  { to: "/admin/attendance", label: "Attendance", icon: CalendarCheck },
  { to: "/admin/reimbursements", label: "Reimbursements", icon: Receipt },
  { to: "/admin/salary", label: "Salary", icon: Wallet },
  { to: "/admin/payments", label: "Payments", icon: FileText },
];

const employeeLinks = [
  { to: "/employee", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/employee/attendance", label: "Attendance", icon: Clock },
  { to: "/employee/bills", label: "Bills", icon: Receipt },
  { to: "/employee/salary", label: "Salary", icon: ClipboardList },
  { to: "/employee/payslips", label: "Payslips", icon: FileText },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const links = user?.role === "admin" ? adminLinks : employeeLinks;

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  return (
    <div className="flex min-h-screen bg-stone-100">
      {/* Sidebar */}
      <aside className="w-64 bg-stone-950 text-stone-50 flex flex-col" data-testid="sidebar">
        <div className="px-6 py-6 border-b border-stone-800">
          <Link to="/" className="block leading-none" data-testid="sidebar-brand">
            <div className="rule-text text-6xl text-white">EMS<span className="text-[#EA580C]">.</span></div>
            <div className="mt-3 text-stone-400 font-bold uppercase tracking-[0.18em]" style={{ fontSize: "0.58rem" }}>
              Sanju Animations<br/>IT Solutions
            </div>
          </Link>
        </div>
        <nav className="flex-1 p-3 space-y-1">
          {links.map((l) => {
            const Icon = l.icon;
            return (
              <NavLink
                key={l.to}
                to={l.to}
                end={l.end}
                data-testid={`nav-${l.label.toLowerCase().replace(/\s/g, '-')}`}
                className={({ isActive }) =>
                  `flex items-center gap-3 px-4 py-3 text-xs font-bold uppercase tracking-[0.18em] transition ${
                    isActive ? "bg-[#EA580C] text-white" : "text-stone-400 hover:bg-stone-900 hover:text-stone-50"
                  }`
                }
              >
                <Icon size={14} />
                {l.label}
              </NavLink>
            );
          })}
        </nav>
        <div className="p-3 border-t border-stone-800">
          <div className="px-4 pb-3">
            <div className="eyebrow text-stone-500">Signed in</div>
            <div className="text-sm mt-0.5 truncate" data-testid="current-user-name">{user?.name}</div>
            <div className="text-xs text-stone-500 truncate">{user?.role}</div>
          </div>
          <button
            onClick={handleLogout}
            data-testid="logout-btn"
            className="w-full flex items-center gap-2 px-4 py-3 text-xs font-bold uppercase tracking-[0.18em] text-stone-400 hover:bg-stone-900 hover:text-white"
          >
            <LogOut size={14} /> Sign out
          </button>
        </div>
      </aside>

      {/* Main */}
      <main className="flex-1 flex flex-col overflow-hidden">
        <header className="bg-white border-b border-stone-200 px-8 py-4 flex items-center justify-between" data-testid="main-header">
          <div>
            <div className="eyebrow">{BRAND}</div>
            <div className="text-xs text-stone-500 mt-0.5">Employee Management System · {new Date().toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" })}</div>
          </div>
          <span className="inline-flex items-center gap-2 text-xs font-bold uppercase tracking-[0.2em] text-stone-500">
            <span className="w-2 h-2 bg-emerald-500 inline-block"></span> Live
          </span>
        </header>

        <div className="flex-1 overflow-y-auto flex flex-col" data-testid="page-content">
          <div className="p-8 flex-1">
            <Outlet />
          </div>
          <footer className="border-t border-stone-200 bg-white px-8 py-5 mt-auto" data-testid="main-footer">
            <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-2 text-xs">
              <div>
                <div className="eyebrow text-stone-900">{BRAND}</div>
                <div className="text-stone-500 mt-0.5">© {new Date().getFullYear()} · Employee Management System · All rights reserved</div>
              </div>
              <div className="eyebrow text-stone-400">v1.2 · Built with precision</div>
            </div>
          </footer>
        </div>
      </main>
    </div>
  );
}
