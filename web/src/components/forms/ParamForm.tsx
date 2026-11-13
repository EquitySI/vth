"use client";

import React from "react";
import { Input } from "@/components/ui";

export interface AlphaParamSpec {
  name: string;
  type: "int" | "float" | "bool" | "str";
  default: any;
}

interface ParamFormProps {
  params: AlphaParamSpec[];
  values: Record<string, any>;
  onChange: (values: Record<string, any>) => void;
}

export function ParamForm({ params = [], values = {}, onChange }: ParamFormProps) {
  if (params.length === 0) {
    return (
      <div className="text-xs text-muted-foreground italic py-2">
        This alpha has no configurable parameters.
      </div>
    );
  }

  const handleFieldChange = (name: string, val: any) => {
    onChange({
      ...values,
      [name]: val,
    });
  };

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
      {params.map((p) => {
        const val = values[p.name] !== undefined ? values[p.name] : p.default;

        if (p.type === "bool") {
          return (
            <div key={p.name} className="flex items-center gap-3 pt-4">
              <input
                id={`param_${p.name}`}
                type="checkbox"
                checked={Boolean(val)}
                onChange={(e) => handleFieldChange(p.name, e.target.checked)}
                className="h-4 w-4 rounded border-border text-primary focus:ring-primary"
              />
              <label htmlFor={`param_${p.name}`} className="text-xs font-semibold text-foreground uppercase tracking-wider">
                {p.name}
              </label>
            </div>
          );
        }

        return (
          <Input
            key={p.name}
            label={`${p.name} (${p.type})`}
            type={p.type === "int" || p.type === "float" ? "number" : "text"}
            step={p.type === "int" ? "1" : "any"}
            value={val !== undefined && val !== null ? String(val) : ""}
            onChange={(e) => {
              const strVal = e.target.value;
              if (p.type === "int") {
                const parsed = parseInt(strVal, 10);
                handleFieldChange(p.name, isNaN(parsed) ? "" : parsed);
              } else if (p.type === "float") {
                const parsed = parseFloat(strVal);
                handleFieldChange(p.name, isNaN(parsed) ? "" : parsed);
              } else {
                handleFieldChange(p.name, strVal);
              }
            }}
          />
        );
      })}
    </div>
  );
}
