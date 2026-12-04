import { useId } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../ui/select";
import { Label } from "../ui/label";

interface FilterSelectProps {
  label: string;
  value: string;
  onValueChange: (value: string) => void;
  options: [string, string][];
  placeholder: string;
}

export function FilterSelect({ label, value, onValueChange, options, placeholder }: FilterSelectProps) {
  const id = useId();
  return (
    <div className="space-y-2 mb-2">
      <Label htmlFor={id}>{label}</Label>
      <Select value={value || "any"} onValueChange={(next) => onValueChange(next === "any" ? "" : next)}>
        <SelectTrigger id={id} className="h-12 w-full"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              onValueChange("");
            }
          }}
          onPointerDown={(event) => event.currentTarget.focus()}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent onEscapeKeyDown={() => onValueChange("")}>
          <SelectItem value="any">{placeholder}</SelectItem>
          {options.map(([value, label]) => (
            <SelectItem key={value} value={value}>
              <div className="flex items-center gap-2">{label}</div>
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
