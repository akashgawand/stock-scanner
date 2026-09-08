"use client";

import * as React from "react";

import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown, ChevronUp } from "lucide-react";

import { cn } from "@/lib/utils";

type NativeSelectProps = React.SelectHTMLAttributes<HTMLSelectElement>;

export type SelectProps = Omit<NativeSelectProps, "onChange"> & {
  onChange?: NativeSelectProps["onChange"];
  onValueChange?: (value: string) => void;
};

type ParsedOption = {
  disabled: boolean;
  key: React.Key;
  label: React.ReactNode;
  value: string;
};

function collectOptions(
  children: React.ReactNode,
  options: ParsedOption[] = [],
): ParsedOption[] {
  React.Children.forEach(children, (child) => {
    if (!React.isValidElement(child)) return;

    if (child.type === "option") {
      const props =
        child.props as React.OptionHTMLAttributes<HTMLOptionElement>;
      const value = String(props.value ?? "");
      options.push({
        disabled: Boolean(props.disabled),
        key: child.key ?? `${value}-${options.length}`,
        label: props.children,
        value,
      });
      return;
    }

    if (child.type === React.Fragment || child.type === "optgroup") {
      const props = child.props as { children?: React.ReactNode };
      collectOptions(props.children, options);
    }
  });

  return options;
}

function normalizeValue(value: NativeSelectProps["value"]): string | undefined {
  if (value === undefined) return undefined;
  if (Array.isArray(value)) return String(value[0] ?? "");
  return String(value);
}

function compatibilityChangeEvent(
  value: string,
): React.ChangeEvent<HTMLSelectElement> {
  const target = { value } as EventTarget & HTMLSelectElement;
  return {
    currentTarget: target,
    target,
  } as React.ChangeEvent<HTMLSelectElement>;
}

/**
 * Custom Radix select that preserves the project's existing native-like
 * `<Select><option /></Select>` API while providing one consistent popup.
 */
const Select = React.forwardRef<HTMLButtonElement, SelectProps>(
  (
    {
      "aria-describedby": ariaDescribedBy,
      "aria-invalid": ariaInvalid,
      "aria-label": ariaLabel,
      autoComplete,
      children,
      className,
      defaultValue,
      dir,
      disabled,
      form,
      id,
      multiple: _multiple,
      name,
      onBlur,
      onChange,
      onFocus,
      onValueChange,
      required,
      size: _size,
      title,
      value,
    },
    ref,
  ) => {
    const emptyId = React.useId();
    const emptyValue = `__radix-empty-${emptyId}__`;
    const options = React.useMemo(() => collectOptions(children), [children]);

    const toInternalValue = React.useCallback(
      (nextValue: string | undefined) =>
        nextValue === "" ? emptyValue : nextValue,
      [emptyValue],
    );
    const fromInternalValue = React.useCallback(
      (nextValue: string) => (nextValue === emptyValue ? "" : nextValue),
      [emptyValue],
    );

    const handleValueChange = (nextValue: string) => {
      const externalValue = fromInternalValue(nextValue);
      onValueChange?.(externalValue);
      onChange?.(compatibilityChangeEvent(externalValue));
    };

    return (
      <SelectPrimitive.Root
        autoComplete={autoComplete}
        defaultValue={toInternalValue(normalizeValue(defaultValue))}
        dir={dir as "ltr" | "rtl" | undefined}
        disabled={disabled}
        form={form}
        name={name}
        onValueChange={handleValueChange}
        required={required}
        value={toInternalValue(normalizeValue(value))}
      >
        <SelectPrimitive.Trigger
          ref={ref}
          id={id}
          aria-describedby={ariaDescribedBy}
          aria-invalid={ariaInvalid}
          aria-label={ariaLabel}
          className={cn(
            "flex h-11 w-full items-center justify-between gap-2 rounded-md border border-input bg-background px-3 py-2 text-left text-sm shadow-[inset_0_1px_1px_hsl(var(--foreground)/0.02)] ring-offset-background transition-colors hover:border-primary/50 hover:bg-accent/40 focus:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50 data-[placeholder]:text-muted-foreground [&>span:first-child]:min-w-0 [&>span:first-child]:truncate",
            className,
          )}
          onBlur={
            onBlur as unknown as React.FocusEventHandler<HTMLButtonElement>
          }
          onFocus={
            onFocus as unknown as React.FocusEventHandler<HTMLButtonElement>
          }
          title={title}
        >
          <SelectPrimitive.Value />
          <SelectPrimitive.Icon asChild>
            <ChevronDown
              aria-hidden="true"
              className="size-4 shrink-0 text-muted-foreground"
            />
          </SelectPrimitive.Icon>
        </SelectPrimitive.Trigger>

        <SelectPrimitive.Portal>
          <SelectPrimitive.Content
            position="popper"
            sideOffset={6}
            className="relative z-[80] max-h-[min(20rem,var(--radix-select-content-available-height))] min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-lg border border-border bg-popover text-popover-foreground shadow-xl data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95"
          >
            <SelectPrimitive.ScrollUpButton className="flex h-8 cursor-default items-center justify-center bg-popover text-muted-foreground">
              <ChevronUp aria-hidden="true" className="size-4" />
            </SelectPrimitive.ScrollUpButton>
            <SelectPrimitive.Viewport className="p-1">
              {options.map((option) => (
                <SelectPrimitive.Item
                  key={option.key}
                  value={option.value === "" ? emptyValue : option.value}
                  disabled={option.disabled}
                  className="relative flex min-h-10 w-full cursor-default select-none items-center rounded-md py-2 pl-3 pr-9 text-sm outline-none focus:bg-accent focus:text-accent-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50"
                >
                  <SelectPrimitive.ItemText>
                    {option.label}
                  </SelectPrimitive.ItemText>
                  <SelectPrimitive.ItemIndicator className="absolute right-3 inline-flex items-center justify-center text-primary">
                    <Check aria-hidden="true" className="size-4" />
                  </SelectPrimitive.ItemIndicator>
                </SelectPrimitive.Item>
              ))}
            </SelectPrimitive.Viewport>
            <SelectPrimitive.ScrollDownButton className="flex h-8 cursor-default items-center justify-center bg-popover text-muted-foreground">
              <ChevronDown aria-hidden="true" className="size-4" />
            </SelectPrimitive.ScrollDownButton>
          </SelectPrimitive.Content>
        </SelectPrimitive.Portal>
      </SelectPrimitive.Root>
    );
  },
);
Select.displayName = "Select";

export { Select };
