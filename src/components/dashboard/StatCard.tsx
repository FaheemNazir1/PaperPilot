import React from 'react';
import { Card } from '../common/Card';
import { LucideIcon } from 'lucide-react';
import { cn } from '../../lib/utils';

interface StatCardProps {
  label: string;
  value: string | number;
  sublabel?: string;
  icon: LucideIcon;
  trend?: string;
}

export const StatCard: React.FC<StatCardProps> = ({
  label,
  value,
  sublabel,
  icon: Icon,
  trend
}) => {
  return (
    <Card className="relative overflow-hidden p-5">
      <div className="flex items-start justify-between">
        <div>
          <p className="text-xs font-medium text-[#737D8C] tracking-wide uppercase">
            {label}
          </p>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-bold font-mono tracking-tight text-[#202735]">
              {value}
            </span>
            {trend && (
              <span className="text-[11px] font-mono text-[#3E6B47] font-medium">
                {trend}
              </span>
            )}
          </div>
          {sublabel && (
            <p className="text-xs text-[#737D8C] mt-1">
              {sublabel}
            </p>
          )}
        </div>
        <div className="p-2 rounded-lg bg-[#E0F8C7] border border-[#B6D894] text-[#202735]">
          <Icon className="w-4 h-4" />
        </div>
      </div>
    </Card>
  );
};
