import * as ToastPrimitives from '@radix-ui/react-toast';
import * as React from 'react';

import { cn } from '../../../lib/utils';

export const ToastAction = React.forwardRef<
  React.ElementRef<typeof ToastPrimitives.Action>,
  React.ComponentPropsWithoutRef<typeof ToastPrimitives.Action>
>(({ className, ...props }, ref) => (
  <ToastPrimitives.Action
    ref={ref}
    className={cn(
      'inline-flex h-8 shrink-0 items-center justify-center rounded-md border bg-transparent px-3 text-sm font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-offset-2 disabled:pointer-events-none disabled:opacity-50',
      // Default variant
      'ring-offset-background hover:bg-secondary focus:ring-ring',
      // Success variant
      'group-[.success]:border-positive/40 group-[.success]:hover:bg-positive/10 group-[.success]:focus:ring-positive',
      // Destructive variant
      'group-[.destructive]:border-negative/40 group-[.destructive]:hover:bg-negative/10 group-[.destructive]:focus:ring-negative',
      // Warning variant
      'group-[.warning]:border-caution/40 group-[.warning]:hover:bg-caution/10 group-[.warning]:focus:ring-caution',
      // Info variant
      'group-[.info]:border-blue-300 group-[.info]:hover:bg-blue-100 group-[.info]:focus:ring-blue-500 dark:group-[.info]:border-blue-700 dark:group-[.info]:hover:bg-blue-900',
      className
    )}
    {...props}
  />
));
ToastAction.displayName = ToastPrimitives.Action.displayName;

export type ToastActionElement = React.ReactElement<typeof ToastAction>;
