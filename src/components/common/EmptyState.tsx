import React from 'react';
import { LucideIcon, FileText } from 'lucide-react';
import { Button } from './Button';

interface EmptyStateProps {
  icon?: LucideIcon;
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
  secondaryActionLabel?: string;
  onSecondaryAction?: () => void;
}

export const EmptyState: React.FC<EmptyStateProps> = ({
  icon: Icon = FileText,
  title,
  description,
  actionLabel,
  onAction,
  secondaryActionLabel,
  onSecondaryAction,
}) => {
  return (
    <div className="flex flex-col items-center justify-center p-8 sm:p-12 text-center bg-white rounded-lg border border-[#E3E7ED] shadow-soft max-w-lg mx-auto my-6">
      <div className="w-11 h-11 rounded-lg bg-[#E0F8C7] border border-[#B6D894] flex items-center justify-center text-[#202735] mb-3.5">
        <Icon className="w-5 h-5" />
      </div>
      <h4 className="text-base font-semibold text-[#202735] mb-1.5">{title}</h4>
      <p className="text-sm text-[#737D8C] max-w-sm mb-5 leading-relaxed">{description}</p>
      <div className="flex flex-wrap items-center justify-center gap-2.5">
        {actionLabel && onAction && (
          <Button variant="primary" size="sm" onClick={onAction}>
            {actionLabel}
          </Button>
        )}
        {secondaryActionLabel && onSecondaryAction && (
          <Button variant="outline" size="sm" onClick={onSecondaryAction}>
            {secondaryActionLabel}
          </Button>
        )}
      </div>
    </div>
  );
};
