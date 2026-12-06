import React from 'react';
import { Info } from 'lucide-react';

interface DemoAlertProps {
  title?: string;
  message?: string;
  description?: string;
  className?: string;
}

export function DemoAlert({
  title = 'Research & Decision-Support Sandbox',
  message,
  description,
  className = '',
}: DemoAlertProps) {
  const displayMessage =
    description ||
    message ||
    'Indicators displayed in this environment reflect calibrated synthetic scenarios aligned to Ethiopian NEML guidelines; recommendations require pharmacist approval.';

  return (
    <div
      className={`flex items-start gap-3 px-4 py-3 rounded-xl border border-slate-200 bg-white/90 text-slate-700 text-xs shadow-2xs ${className}`}
      role="note"
    >
      <div className="w-6 h-6 rounded-md bg-blue-50 border border-blue-200/80 text-blue-700 flex items-center justify-center shrink-0 mt-0.5">
        <Info className="w-3.5 h-3.5" />
      </div>
      <div>
        <span className="font-semibold text-slate-900 block">{title}</span>
        <span className="text-slate-600 leading-relaxed mt-0.5 block">{displayMessage}</span>
      </div>
    </div>
  );
}

export default DemoAlert;
