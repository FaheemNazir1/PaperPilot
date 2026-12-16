import React from 'react';
import { cn } from '../../lib/utils';
import { Loader2 } from 'lucide-react';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'outline' | 'ghost' | 'danger';
  size?: 'sm' | 'md' | 'lg';
  isLoading?: boolean;
  leftIcon?: React.ReactNode;
  rightIcon?: React.ReactNode;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  (
    {
      children,
      variant = 'secondary',
      size = 'md',
      isLoading = false,
      leftIcon,
      rightIcon,
      className,
      disabled,
      ...props
    },
    ref
  ) => {
    const baseStyles =
      'inline-flex items-center justify-center font-medium rounded-lg transition-all duration-150 focus:outline-none focus:ring-2 focus:ring-[#35415A]/30 focus:ring-offset-1 focus:ring-offset-[#F5F6F8] disabled:opacity-50 disabled:cursor-not-allowed select-none active:scale-[0.985] cursor-pointer';

    const variantStyles = {
      primary:
        'bg-[#B6D894] hover:bg-[#A6CD80] active:bg-[#99C270] text-[#202735] font-semibold border border-[#9CC278] shadow-soft',
      secondary:
        'bg-white hover:bg-[#F5F6F8] text-[#35415A] border border-[#E3E7ED] hover:border-[#CBD2DC]',
      outline:
        'bg-white hover:bg-[#F5F6F8] text-[#202735] border border-[#E3E7ED] hover:border-[#35415A]/40',
      ghost:
        'bg-transparent hover:bg-[#E9ECF1] text-[#35415A] hover:text-[#202735]',
      danger:
        'bg-[#FDF2F3] hover:bg-[#FAE4E6] text-[#9B3B42] border border-[#ECC8CB]',
    };

    const sizeStyles = {
      sm: 'text-xs px-3 py-1.5 gap-1.5',
      md: 'text-sm px-4 py-2 gap-2',
      lg: 'text-sm px-5 py-2.5 gap-2.5 font-semibold',
    };

    return (
      <button
        ref={ref}
        disabled={disabled || isLoading}
        className={cn(baseStyles, variantStyles[variant], sizeStyles[size], className)}
        {...props}
      >
        {isLoading ? <Loader2 className="w-4 h-4 animate-spin text-current" /> : leftIcon}
        <span>{children}</span>
        {!isLoading && rightIcon}
      </button>
    );
  }
);

Button.displayName = 'Button';
