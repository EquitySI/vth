import { MoreVertical } from "lucide-react";
import React, { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import type { BotInfo, Department } from "../../api/bots-types";
import { Badge } from "../ui";
import { BotAvatar } from "./BotAvatar";

export interface MenuItem {
  label: string;
  onClick: () => void;
  disabled?: boolean;
  danger?: boolean;
}

export function ActionMenu({
  items,
  label = "Actions",
}: {
  items: MenuItem[];
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [focusIndex, setFocusIndex] = useState(-1);
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    if (!open) {
      setFocusIndex(-1);
      return;
    }
    const onMouseDown = (e: MouseEvent) => {
      if (!containerRef.current?.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onMouseDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onMouseDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  useEffect(() => {
    if (open && focusIndex >= 0 && itemRefs.current[focusIndex]) {
      itemRefs.current[focusIndex]?.focus();
    }
  }, [open, focusIndex]);

  const handleButtonKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      setOpen(true);
      setFocusIndex(0);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setOpen(true);
      setFocusIndex(items.length - 1);
    }
  };

  const handleMenuKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setFocusIndex((prev) => (prev + 1) % items.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setFocusIndex((prev) => (prev - 1 + items.length) % items.length);
    } else if (e.key === "Tab") {
      setOpen(false);
    }
  };

  return (
    <div className="relative inline-block text-left" ref={containerRef} onClick={(e) => e.stopPropagation()}>
      <button
        ref={buttonRef}
        type="button"
        className="iconbtn"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={label}
        onClick={() => setOpen(!open)}
        onKeyDown={handleButtonKeyDown}
      >
        <MoreVertical size={16} />
      </button>

      {open && (
        <div
          role="menu"
          aria-label={label}
          className="menu right-0 w-44"
          onKeyDown={handleMenuKeyDown}
        >
          {items.map((item, idx) => (
            <button
              key={item.label}
              ref={(el) => {
                itemRefs.current[idx] = el;
              }}
              role="menuitem"
              disabled={item.disabled}
              className={`w-full text-left px-2.5 py-1.5 text-xs rounded-md flex items-center justify-between ${
                item.danger
                  ? "text-bad hover:bg-bad-bg"
                  : "text-fg hover:bg-hover"
              } disabled:opacity-40 disabled:cursor-not-allowed`}
              onClick={() => {
                setOpen(false);
                item.onClick();
              }}
            >
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export interface BotRowProps {
  bot: BotInfo;
  department?: Department | null;
  isHead?: boolean;
  canMoveUp?: boolean;
  canMoveDown?: boolean;
  onMoveTo?: (bot: BotInfo) => void;
  onMoveUp?: (bot: BotInfo) => void;
  onMoveDown?: (bot: BotInfo) => void;
  onMakeHead?: (bot: BotInfo) => void;
  onToggleEnabled?: (bot: BotInfo) => void;
  onDelete?: (bot: BotInfo) => void;
}

export function BotRow({
  bot,
  department,
  isHead = false,
  canMoveUp = false,
  canMoveDown = false,
  onMoveTo,
  onMoveUp,
  onMoveDown,
  onMakeHead,
  onToggleEnabled,
  onDelete,
}: BotRowProps) {
  const navigate = useNavigate();
  const harnessText = `${bot.harness.name ?? "default"} · ${bot.harness.model ?? "default"}`;

  const menuItems: MenuItem[] = [
    {
      label: "Open",
      onClick: () => navigate(`/bots/${bot.id}`),
    },
    ...(onMoveTo
      ? [
          {
            label: "Move to...",
            onClick: () => onMoveTo(bot),
          },
        ]
      : []),
    ...(department && onMoveUp
      ? [
          {
            label: "Move up",
            disabled: !canMoveUp,
            onClick: () => onMoveUp(bot),
          },
        ]
      : []),
    ...(department && onMoveDown
      ? [
          {
            label: "Move down",
            disabled: !canMoveDown,
            onClick: () => onMoveDown(bot),
          },
        ]
      : []),
    ...(department && onMakeHead
      ? [
          {
            label: isHead ? "Clear head" : "Make head",
            onClick: () => onMakeHead(bot),
          },
        ]
      : []),
    ...(onToggleEnabled
      ? [
          {
            label: bot.enabled ? "Disable" : "Enable",
            onClick: () => onToggleEnabled(bot),
          },
        ]
      : []),
    ...(onDelete
      ? [
          {
            label: "Delete",
            danger: true,
            onClick: () => onDelete(bot),
          },
        ]
      : []),
  ];

  return (
    <li
      className="flex items-center justify-between gap-3 p-2.5 rounded-lg hover:bg-hover/60 cursor-pointer transition-colors"
      onClick={() => navigate(`/bots/${bot.id}`)}
      data-testid={`bot-row-${bot.id}`}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <BotAvatar bot={bot} size={28} />
        <div className="min-w-0 flex flex-col">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className="font-medium text-sm text-fg truncate">{bot.name}</span>
            <span className="font-mono text-xs text-muted">@{bot.id}</span>
            {isHead && <Badge kind="accent" title="Manages this department">Head</Badge>}
            {!bot.enabled && <Badge kind="warn">Disabled</Badge>}
          </div>
          <span className="text-xs text-muted truncate">{harnessText}</span>
        </div>
      </div>

      <div className="flex items-center shrink-0">
        <ActionMenu items={menuItems} label={`Actions for ${bot.name}`} />
      </div>
    </li>
  );
}
