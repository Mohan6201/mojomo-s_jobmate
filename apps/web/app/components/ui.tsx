'use client';

import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';
import { CheckCircle2, Info, AlertCircle, X, Loader2 } from 'lucide-react';

export function cn(...inputs: Array<string | undefined | null | false>) {
  return twMerge(clsx(inputs));
}

export function GlassCard({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      className={cn(
        'rounded-2xl border border-[var(--jm-border)] bg-[var(--jm-surface)] shadow-sm transition-[border-color,background-color] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)]',
        className
      )}
    >
      {children}
    </div>
  );
}

export function Pill({
  tone = 'neutral',
  className,
  children,
}: {
  tone?: 'neutral' | 'emerald' | 'lime' | 'amber' | 'rose' | 'sky';
  className?: string;
  children: React.ReactNode;
}) {
  const styles: Record<string, string> = {
    neutral: 'border-[var(--jm-border)] bg-[var(--jm-elevated)] text-[var(--jm-muted)]',
    emerald: 'border-emerald-500/30 bg-emerald-500/12 text-emerald-500',
    lime: 'border-emerald-400/35 bg-emerald-400/14 text-emerald-400',
    amber: 'border-amber-500/35 bg-amber-400/14 text-amber-500',
    rose: 'border-rose-500/35 bg-rose-400/14 text-rose-500',
    sky: 'border-sky-500/35 bg-sky-400/14 text-sky-500',
  };
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold tracking-wide tabular-nums',
        styles[tone] || styles.neutral,
        className
      )}
    >
      {children}
    </span>
  );
}

export function ActionButton({
  variant = 'primary',
  size = 'md',
  loading = false,
  className,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
  size?: 'sm' | 'md';
  loading?: boolean;
}) {
  const variants: Record<string, string> = {
    primary:
      'border border-emerald-400/25 bg-[var(--jm-accent)] text-[var(--jm-accent-ink)] shadow-[inset_0_1px_0_rgba(255,255,255,0.22),0_1px_2px_rgba(0,0,0,0.2)] hover:brightness-110',
    secondary:
      'border border-[var(--jm-border-strong)] bg-[var(--jm-elevated)] text-[var(--jm-text)] shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] hover:border-[var(--jm-accent)] hover:bg-[var(--jm-surface)]',
    ghost:
      'border border-transparent text-[var(--jm-muted)] hover:bg-[var(--jm-elevated)] hover:text-[var(--jm-text)]',
    danger:
      'border border-rose-500/35 bg-rose-500/12 text-rose-400 hover:bg-rose-500/22',
  };
  const sizes: Record<string, string> = {
    sm: 'h-8 px-3 text-xs rounded-lg',
    md: 'h-9 px-4 text-sm rounded-xl',
  };
  return (
    <button
      {...props}
      disabled={props.disabled || loading}
      className={cn(
        'inline-flex items-center justify-center gap-2 font-semibold transition-[transform,background-color,border-color,opacity,filter] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] active:scale-[0.97] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--jm-accent)] disabled:cursor-not-allowed disabled:opacity-50',
        variants[variant],
        sizes[size],
        className
      )}
    >
      {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
      {children}
    </button>
  );
}

export function ToggleSwitch({
  checked,
  onChange,
  label,
  description,
  disabled = false,
}: {
  checked: boolean;
  onChange: (next: boolean) => void;
  label: string;
  description?: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="group flex w-full items-center justify-between gap-4 rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)] px-3.5 py-2.5 text-left transition-[border-color,background-color,transform] duration-150 ease-[cubic-bezier(0.23,1,0.32,1)] active:scale-[0.99] hover:border-[var(--jm-border-strong)] disabled:opacity-50"
    >
      <div className="min-w-0">
        <span className="block text-xs font-semibold text-[var(--jm-text)]">{label}</span>
        {description && <span className="mt-0.5 block text-[11px] text-[var(--jm-muted)]">{description}</span>}
      </div>
      <span
        aria-hidden="true"
        className={cn(
          'relative inline-flex h-5 w-9 shrink-0 items-center rounded-full border transition-[background-color,border-color] duration-180 ease-[cubic-bezier(0.23,1,0.32,1)]',
          checked
            ? 'border-emerald-400/50 bg-[var(--jm-accent)]'
            : 'border-[var(--jm-border-strong)] bg-[var(--jm-surface)]'
        )}
      >
        <span
          className={cn(
            'inline-block h-3.5 w-3.5 rounded-full bg-white shadow-sm transition-transform duration-180 ease-[cubic-bezier(0.23,1,0.32,1)]',
            checked ? 'translate-x-[18px]' : 'translate-x-[2px]'
          )}
        />
      </span>
    </button>
  );
}

export function SkeletonBlock({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn('animate-pulse rounded-xl border border-[var(--jm-border)] bg-[var(--jm-elevated)]', className)}
    />
  );
}

export function SlideDrawer({
  open,
  onClose,
  title,
  subtitle,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs jm-animate-backdrop">
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="jm-animate-drawer relative z-10 flex h-full w-full max-w-2xl flex-col border-l border-[var(--jm-border-strong)] bg-[var(--jm-surface)] shadow-2xl"
      >
        <header className="flex items-start justify-between gap-4 border-b border-[var(--jm-border)] px-6 py-4">
          <div className="min-w-0">
            <h2 className="truncate text-lg font-bold text-[var(--jm-text)]">{title}</h2>
            {subtitle && <p className="mt-0.5 truncate text-xs text-[var(--jm-muted)]">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="rounded-lg border border-[var(--jm-border)] p-1.5 text-[var(--jm-muted)] transition-[transform,background-color,color] duration-150 active:scale-[0.95] hover:bg-[var(--jm-elevated)] hover:text-[var(--jm-text)]"
          >
            <X className="h-4 w-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
      </aside>
    </div>
  );
}

export function DialogModal({
  open,
  onClose,
  title,
  description,
  disableAnimation = false,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description?: string;
  disableAnimation?: boolean;
  children: React.ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className={cn(
        'fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-xs',
        !disableAnimation && 'jm-animate-backdrop'
      )}
    >
      <div className="absolute inset-0" onClick={onClose} aria-hidden="true" />
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={cn(
          'relative z-10 w-full max-w-lg rounded-2xl border border-[var(--jm-border-strong)] bg-[var(--jm-surface)] p-6 shadow-2xl',
          !disableAnimation && 'jm-animate-modal'
        )}
      >
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-[var(--jm-text)]">{title}</h2>
            {description && <p className="mt-1 text-xs text-[var(--jm-muted)]">{description}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="rounded-lg border border-[var(--jm-border)] p-1 text-[var(--jm-muted)] transition-[transform,background-color] duration-150 active:scale-[0.95] hover:bg-[var(--jm-elevated)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

type ToastTone = 'info' | 'success' | 'error';
type ToastItem = { id: number; title: string; detail?: string; tone: ToastTone };

const ToastCtx = createContext<{
  push: (title: string, opts?: { detail?: string; tone?: ToastTone }) => void;
}>({
  push: () => {},
});

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: number) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const push = useCallback(
    (title: string, opts?: { detail?: string; tone?: ToastTone }) => {
      const id = Date.now() + Math.floor(Math.random() * 1000);
      setToasts((prev) => [...prev.slice(-2), { id, title, detail: opts?.detail, tone: opts?.tone || 'info' }]);
      setTimeout(() => dismiss(id), 4500);
    },
    [dismiss]
  );

  return (
    <ToastCtx.Provider value={{ push }}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-full max-w-sm flex-col gap-2 px-4 sm:px-0"
      >
        {toasts.map((item) => (
          <div
            key={item.id}
            className="jm-animate-toast pointer-events-auto flex items-start gap-2.5 rounded-xl border border-[var(--jm-border-strong)] bg-[var(--jm-surface)] p-3 text-xs shadow-xl"
          >
            {item.tone === 'success' ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            ) : item.tone === 'error' ? (
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            ) : (
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            )}
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-[var(--jm-text)]">{item.title}</p>
              {item.detail && <p className="mt-0.5 truncate text-[var(--jm-muted)]">{item.detail}</p>}
            </div>
            <button
              type="button"
              onClick={() => dismiss(item.id)}
              aria-label="Dismiss notification"
              className="rounded-md p-0.5 text-[var(--jm-muted)] hover:text-[var(--jm-text)]"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export function useToast() {
  return useContext(ToastCtx);
}
