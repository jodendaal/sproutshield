"use client";

import React, { useEffect, useId, useMemo, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";

export interface AppComboboxOption {
  value: string;
  label: string;
  subtitle?: string;
}

interface AppComboboxProps {
  value: string;
  onChange: (value: string) => void;
  onSelectOption?: (option: AppComboboxOption) => void;
  onSubmitValue?: (value: string) => void;
  options: AppComboboxOption[];
  placeholder?: string;
  actionLabel?: string;
  maxVisible?: number;
  style?: React.CSSProperties;
  inputStyle?: React.CSSProperties;
}

export default function AppCombobox({
  value,
  onChange,
  onSelectOption,
  onSubmitValue,
  options,
  placeholder,
  actionLabel,
  maxVisible = 30,
  style,
  inputStyle,
}: AppComboboxProps) {
  const [open, setOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listboxId = useId();

  const filteredOptions = useMemo(() => {
    const query = value.trim().toLowerCase();
    if (!query) return options.slice(0, maxVisible);
    return options
      .filter(
        (opt) =>
          opt.label.toLowerCase().includes(query) ||
          opt.value.toLowerCase().includes(query) ||
          (opt.subtitle && opt.subtitle.toLowerCase().includes(query))
      )
      .slice(0, maxVisible);
  }, [options, value, maxVisible]);

  useEffect(() => {
    function handleOutsideClick(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
        setHighlightedIndex(-1);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  useEffect(() => {
    if (highlightedIndex >= filteredOptions.length) {
      setHighlightedIndex(filteredOptions.length > 0 ? 0 : -1);
    }
  }, [filteredOptions.length, highlightedIndex]);

  function selectOption(option: AppComboboxOption) {
    if (onSelectOption) {
      onSelectOption(option);
    } else {
      onChange(option.value);
    }
    setOpen(false);
    setHighlightedIndex(-1);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "ArrowDown") {
      if (filteredOptions.length > 0) {
        e.preventDefault();
        setOpen(true);
        setHighlightedIndex((prev) => (prev + 1) % filteredOptions.length);
      }
      return;
    }

    if (e.key === "ArrowUp") {
      if (filteredOptions.length > 0) {
        e.preventDefault();
        setOpen(true);
        setHighlightedIndex((prev) => (prev <= 0 ? filteredOptions.length - 1 : prev - 1));
      }
      return;
    }

    if (e.key === "Escape") {
      if (open) {
        e.preventDefault();
        setOpen(false);
        setHighlightedIndex(-1);
      }
      return;
    }

    if (e.key === "Enter") {
      if (open && highlightedIndex >= 0 && highlightedIndex < filteredOptions.length) {
        e.preventDefault();
        selectOption(filteredOptions[highlightedIndex]);
        return;
      }
      if (onSubmitValue) {
        e.preventDefault();
        onSubmitValue(value);
        setOpen(false);
        setHighlightedIndex(-1);
      }
    }
  }

  const showDropdown = open && filteredOptions.length > 0;

  return (
    <div
      ref={containerRef}
      style={{
        position: "relative",
        flex: 1,
        minWidth: 200,
        ...style,
      }}
    >
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-expanded={showDropdown}
        aria-controls={listboxId}
        aria-autocomplete="list"
        autoComplete="off"
        placeholder={placeholder}
        value={value}
        onFocus={() => {
          if (options.length > 0) setOpen(true);
        }}
        onChange={(e) => {
          onChange(e.target.value);
          if (options.length > 0) setOpen(true);
          setHighlightedIndex(-1);
        }}
        onKeyDown={handleKeyDown}
        style={{
          width: "100%",
          paddingRight: options.length > 0 ? "2.25rem" : undefined,
          ...inputStyle,
        }}
      />

      {options.length > 0 && (
        <span
          role="button"
          tabIndex={-1}
          aria-label={showDropdown ? "Close app suggestions" : "Show recent apps"}
          onMouseDown={(e) => {
            e.preventDefault();
            const next = !open;
            setOpen(next);
            if (next) inputRef.current?.focus();
          }}
          style={{
            position: "absolute",
            right: "0.35rem",
            top: "50%",
            transform: "translateY(-50%)",
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            width: "1.75rem",
            height: "1.75rem",
            borderRadius: "0.375rem",
            color: "var(--muted)",
            cursor: "pointer",
            userSelect: "none",
          }}
        >
          <ChevronDown
            size={16}
            style={{
              transition: "transform 140ms ease",
              transform: showDropdown ? "rotate(180deg)" : "rotate(0deg)",
            }}
          />
        </span>
      )}

      {showDropdown && (
        <div
          id={listboxId}
          role="listbox"
          style={{
            position: "absolute",
            top: "calc(100% + 4px)",
            left: 0,
            right: 0,
            zIndex: 40,
            maxHeight: 240,
            overflowY: "auto",
            background: "var(--card)",
            border: "1px solid var(--border)",
            borderRadius: "0.5rem",
            boxShadow: "0 10px 25px rgba(15, 23, 42, 0.12)",
            padding: "0.25rem",
          }}
        >
          {filteredOptions.map((opt, idx) => {
            const isHighlighted = idx === highlightedIndex;
            return (
              <div
                key={opt.value}
                role="option"
                aria-selected={isHighlighted}
                onMouseEnter={() => setHighlightedIndex(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  selectOption(opt);
                }}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: "0.5rem",
                  padding: "0.5rem 0.65rem",
                  borderRadius: "0.375rem",
                  cursor: "pointer",
                  background: isHighlighted ? "var(--bg)" : "transparent",
                  color: "var(--text)",
                  fontSize: "0.9rem",
                  transition: "background 100ms ease",
                }}
              >
                <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  <strong style={{ fontWeight: 600 }}>{opt.label}</strong>
                  {opt.subtitle && opt.subtitle.toLowerCase() !== opt.label.toLowerCase() && (
                    <span style={{ color: "var(--muted)", fontSize: "0.8rem", marginLeft: "0.4rem" }}>
                      ({opt.subtitle})
                    </span>
                  )}
                </span>
                {actionLabel && (
                  <span
                    className="badge"
                    style={{
                      fontSize: "0.74rem",
                      flexShrink: 0,
                      background: isHighlighted ? "var(--primary)" : undefined,
                      color: isHighlighted ? "#ffffff" : undefined,
                    }}
                  >
                    {actionLabel}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
