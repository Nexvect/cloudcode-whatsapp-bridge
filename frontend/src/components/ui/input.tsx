"use client";

import { Eye, EyeOff } from "lucide-react";
import {
  useLayoutEffect,
  useRef,
  useState,
  type InputHTMLAttributes,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
} from "react";

import { cn } from "@/components/ui/cn";

export const controlClasses = cn(
  "w-full rounded-md border border-line-strong bg-surface px-3 text-sm text-fg shadow-xs",
  "placeholder:text-fg-subtle transition-[border-color,box-shadow] duration-150",
  "hover:border-fg-subtle/60 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/20 focus-visible:outline-none",
  "disabled:cursor-not-allowed disabled:bg-subtle disabled:text-fg-muted",
  "aria-invalid:border-danger aria-invalid:focus-visible:ring-danger/20",
);

export function Input({ className, ...input }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn(controlClasses, "h-9 py-1.5", className)} {...input} />;
}

/**
 * A password box with a Show / Hide button, so people can check what they typed. Pasting and
 * password managers keep working (WCAG 3.3.8): the field is a normal password input.
 */
export function PasswordInput({ className, ...input }: InputHTMLAttributes<HTMLInputElement>) {
  const [visible, setVisible] = useState(false);
  return (
    <div className="relative">
      <Input {...input} type={visible ? "text" : "password"} className={cn("pr-10", className)} />
      <button
        type="button"
        aria-label="Show password"
        aria-pressed={visible}
        aria-controls={input.id}
        onClick={() => setVisible((value) => !value)}
        className="text-fg-muted hover:text-fg focus-visible:ring-ring/40 absolute inset-y-0 right-0 flex w-9 items-center justify-center rounded-r-md focus-visible:ring-3 focus-visible:outline-none"
      >
        {visible ? (
          <EyeOff aria-hidden="true" className="size-4" />
        ) : (
          <Eye aria-hidden="true" className="size-4" />
        )}
      </button>
    </div>
  );
}

type TextareaProps = TextareaHTMLAttributes<HTMLTextAreaElement> & {
  /** Grow with the content up to `maxRows`, then scroll. */
  autoGrow?: boolean;
  maxRows?: number;
};

export function Textarea({
  className,
  autoGrow = false,
  maxRows = 10,
  ...textarea
}: TextareaProps) {
  const ref = useRef<HTMLTextAreaElement>(null);
  const { value } = textarea;
  useLayoutEffect(() => {
    const element = ref.current;
    if (!autoGrow || !element) return;
    element.style.height = "auto";
    const lineHeight = parseFloat(getComputedStyle(element).lineHeight) || 20;
    const max = lineHeight * maxRows + 16;
    element.style.height = `${Math.min(element.scrollHeight + 2, max)}px`;
  }, [autoGrow, maxRows, value]);
  return (
    <textarea
      ref={ref}
      className={cn(controlClasses, "min-h-16 py-2", autoGrow && "resize-none", className)}
      {...textarea}
    />
  );
}

/**
 * A styled native <select>. Native keeps form submission, mobile pickers and the existing tests;
 * the chevron is drawn with a background image so no extra element is needed.
 */
export function NativeSelect({ className, ...select }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <select
      className={cn(
        controlClasses,
        "h-9 cursor-pointer appearance-none bg-[length:16px] bg-[right_0.5rem_center] bg-no-repeat py-1.5 pr-8",
        "bg-[url('data:image/svg+xml;utf8,<svg%20xmlns=%22http://www.w3.org/2000/svg%22%20viewBox=%220%200%2024%2024%22%20fill=%22none%22%20stroke=%22%23888%22%20stroke-width=%222%22%20stroke-linecap=%22round%22%20stroke-linejoin=%22round%22><path%20d=%22m7%2010%205%205%205-5%22/></svg>')]",
        className,
      )}
      {...select}
    />
  );
}
