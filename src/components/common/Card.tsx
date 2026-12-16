import React from 'react';
import { cn } from '../../lib/utils';

interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
  variant?: 'default' | 'subtle' | 'interactive' | 'highlight';
  className?: string;
}

export const Card: React.FC<CardProps> = ({
  children,
  variant = 'default',
  className,
  ...props
}) => {
  const variantStyles = {
    default: 'bg-white border border-[#E3E7ED] shadow-soft',
    subtle: 'bg-[#F5F6F8] border border-[#E3E7ED]',
    interactive:
      'bg-white border border-[#E3E7ED] shadow-soft hover:border-[#35415A]/35 hover:shadow-elevated transition-all duration-150 cursor-pointer',
    highlight: 'bg-[#EFFCE1]/60 border border-[#B6D894]',
  };

  return (
    <div
      className={cn('rounded-lg p-5 text-[#202735]', variantStyles[variant], className)}
      {...props}
    >
      {children}
    </div>
  );
};
