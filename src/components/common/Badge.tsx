import React from 'react';
import { cn } from '../../lib/utils';

interface BadgeProps {
  children: React.ReactNode;
  variant?: 'default' | 'accent' | 'lime' | 'success' | 'warning' | 'danger' | 'neutral' | 'outline';
  size?: 'sm' | 'md';
  className?: string;
}

export const Badge: React.FC<BadgeProps> = ({
  children,
  variant = 'default',
  size = 'sm',
  className,
}) => {
  const variantStyles = {
    default: 'bg-[#F5F6F8] text-[#35415A] border border-[#E3E7ED]',
    accent: 'bg-[#E0F8C7] text-[#202735] border border-[#B6D894]',
    lime: 'bg-[#EFFCE1] text-[#202735] border border-[#B6D894]',
    success: 'bg-[#E6F4E7] text-[#265231] border border-[#B6D894]',
    warning: 'bg-[#FBF4E4] text-[#7D5817] border border-[#E7D4A6]',
    danger: 'bg-[#FDF2F3] text-[#9B3B42] border border-[#ECC8CB]',
    neutral: 'bg-[#EEF0F4] text-[#35415A] border border-[#E3E7ED]',
    outline: 'bg-white text-[#737D8C] border border-[#E3E7ED]',
  };

  const sizeStyles = {
    sm: 'text-[11px] px-2 py-0.5 rounded font-medium tracking-wide',
    md: 'text-xs px-2.5 py-1 rounded-md font-medium',
  };

  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 transition-colors whitespace-nowrap',
        variantStyles[variant],
        sizeStyles[size],
        className
      )}
    >
      {children}
    </span>
  );
};
