import { Fragment, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A value written by someone (a name, a title, the words of an alert) inside a page of the other direction: its own
 * bidi run (`<bdi>`), laid out by its own first letter (`dir="auto"`), so the page's punctuation stays where it
 * belongs ("... failed." ends on the right side of an English sentence in an Arabic row). The global `bdi` rule is the
 * mono face of numbers, so the face is the page's own here: use `Num` for numbers, times and codes.
 */
export function Iso({ children, className }: { children: ReactNode; className?: string }) {
  return <bdi dir="auto" className={cn("font-sans", className)}>{children}</bdi>;
}

/**
 * A translated message with values drawn as nodes: `<Msg text={t("today.kpi.latest")} values={{ name: <Iso>{name}</Iso> }} />`.
 * `text` is the message with its `{name}` placeholders still in it (`t(key)` with no params leaves them; `tc` only fills
 * `{count}`); each placeholder with a value is replaced by that node, the rest of the sentence stays plain text.
 */
export function Msg({ text, values }: { text: string; values: Record<string, ReactNode> }) {
  return (
    <>
      {text.split(/(\{\w+\})/).map((part, index) => {
        const name = /^\{(\w+)\}$/.exec(part)?.[1];
        return <Fragment key={index}>{name !== undefined && name in values ? values[name] : part}</Fragment>;
      })}
    </>
  );
}
