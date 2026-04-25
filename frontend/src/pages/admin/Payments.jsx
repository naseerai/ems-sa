import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { Button } from "../../components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../../components/ui/table";
import { Download } from "lucide-react";

export default function Payments() {
  const [items, setItems] = useState([]);
  useEffect(() => { api.get("/salary/payments").then((r) => setItems(r.data)); }, []);

  const download = (id) => {
    const token = localStorage.getItem("ems_token");
    window.open(`${process.env.REACT_APP_BACKEND_URL}/api/payslip/${id}?auth=${token}`, "_blank");
  };

  const badge = (s) => ({
    processing: "bg-amber-50 text-amber-700 border-amber-300",
    paid: "bg-emerald-50 text-emerald-700 border-emerald-300",
  }[s] || "bg-zinc-100");

  return (
    <div className="space-y-6" data-testid="admin-payments-page">
      <div>
        <div className="eyebrow mb-2">04 / Ledger</div>
        <h1 className="rule-text text-5xl">Payments.</h1>
      </div>
      <div className="bg-white border border-zinc-200">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="eyebrow">Employee</TableHead>
              <TableHead className="eyebrow">Period</TableHead>
              <TableHead className="eyebrow">Base</TableHead>
              <TableHead className="eyebrow">Reimb</TableHead>
              <TableHead className="eyebrow">Bonus</TableHead>
              <TableHead className="eyebrow">Ded</TableHead>
              <TableHead className="eyebrow">Total</TableHead>
              <TableHead className="eyebrow">Status</TableHead>
              <TableHead className="eyebrow text-right">Payslip</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {items.length === 0 ? (
              <TableRow><TableCell colSpan={9} className="text-center py-12 text-zinc-500 text-sm">No payments processed yet.</TableCell></TableRow>
            ) : items.map((p) => (
              <TableRow key={p.id} data-testid={`payment-row-${p.id}`}>
                <TableCell className="font-bold">{p.employee_name}<div className="text-xs text-zinc-500 font-normal">{p.employee_id}</div></TableCell>
                <TableCell>{String(p.month).padStart(2,"0")}/{p.year}</TableCell>
                <TableCell className="font-mono">₹ {p.base_salary.toFixed(2)}</TableCell>
                <TableCell className="font-mono">₹ {p.reimbursement_total.toFixed(2)}</TableCell>
                <TableCell className="font-mono">₹ {p.bonus.toFixed(2)}</TableCell>
                <TableCell className="font-mono">₹ {p.deduction.toFixed(2)}</TableCell>
                <TableCell className="font-mono font-bold">₹ {p.total.toFixed(2)}</TableCell>
                <TableCell><span className={`eyebrow px-2 py-1 border ${badge(p.status)}`}>{p.status}</span></TableCell>
                <TableCell className="text-right">
                  <Button size="sm" variant="ghost" className="rounded-none h-8 uppercase tracking-[0.18em] text-xs font-bold" onClick={() => download(p.id)} data-testid={`download-payslip-${p.id}`}>
                    <Download size={12} className="mr-1" /> PDF
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
