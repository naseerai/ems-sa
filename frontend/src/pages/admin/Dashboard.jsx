import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { Users, Receipt, Clock, FileText, Banknote } from "lucide-react";

const StatCard = ({ label, value, icon: Icon, accent }) => (
  <div className="bg-white border border-zinc-200 p-6" data-testid={`stat-${label.replace(/\s/g, '-').toLowerCase()}`}>
    <div className="flex items-start justify-between">
      <div>
        <div className="eyebrow">{label}</div>
        <div className="rule-text text-4xl mt-3">{value}</div>
      </div>
      <div className={`p-3 border ${accent}`}>
        <Icon size={18} />
      </div>
    </div>
  </div>
);

export default function AdminDashboard() {
  const [stats, setStats] = useState(null);

  useEffect(() => {
    api.get("/admin/stats").then((r) => setStats(r.data)).catch(() => {});
  }, []);

  return (
    <div className="space-y-8" data-testid="admin-dashboard">
      <div>
        <div className="eyebrow mb-2">00 / Overview</div>
        <h1 className="rule-text text-5xl">Control Room.</h1>
        <p className="text-sm text-zinc-500 mt-2 max-w-2xl">Live operational snapshot of your organization.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
        <StatCard label="Total Employees" value={stats?.total_employees ?? "—"} icon={Users} accent="border-zinc-300 bg-zinc-50" />
        <StatCard label="Present Today" value={stats?.today_present ?? "—"} icon={Clock} accent="border-emerald-300 bg-emerald-50 text-emerald-700" />
        <StatCard label="Pending Bills" value={stats?.pending_reimbursements ?? "—"} icon={Receipt} accent="border-amber-300 bg-amber-50 text-amber-700" />
        <StatCard label="Salary Requests" value={stats?.pending_salary_requests ?? "—"} icon={Banknote} accent="border-[#EA580C] bg-[#EA580C]/5 text-[#EA580C]" />
        <StatCard label="Processing" value={stats?.processing_payments ?? "—"} icon={FileText} accent="border-zinc-300 bg-zinc-50" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 bg-white border border-zinc-200 p-6">
          <div className="eyebrow mb-4">Salary Rules (Per Employee)</div>
          <div className="space-y-3 text-sm">
            <div className="flex justify-between border-b border-zinc-100 pb-2"><span className="text-zinc-500">Monthly Base</span><span className="font-bold">Configured per employee</span></div>
            <div className="flex justify-between border-b border-zinc-100 pb-2"><span className="text-zinc-500">Working Days</span><span className="font-bold">30 / month</span></div>
            <div className="flex justify-between border-b border-zinc-100 pb-2"><span className="text-zinc-500">Per Day</span><span className="font-bold">Monthly ÷ 30</span></div>
            <div className="flex justify-between border-b border-zinc-100 pb-2"><span className="text-zinc-500">Per Hour</span><span className="font-bold">Per Day ÷ 4</span></div>
            <div className="flex justify-between"><span className="text-zinc-500">Full Day Threshold</span><span className="font-bold">≥ 3 hrs full / &lt; 3 hrs hourly</span></div>
          </div>
        </div>
        <div className="bg-zinc-950 text-zinc-50 p-6 flex flex-col justify-between">
          <div>
            <div className="eyebrow text-zinc-500">Note</div>
            <div className="rule-text text-3xl mt-3 leading-tight">Every hour logged computes in real time.</div>
          </div>
          <div className="text-xs text-zinc-400 mt-8 leading-relaxed">Auto-calculated payroll uses monthly attendance. Transfers are scheduled with a 24-hour processing window before being marked paid.</div>
        </div>
      </div>
    </div>
  );
}
