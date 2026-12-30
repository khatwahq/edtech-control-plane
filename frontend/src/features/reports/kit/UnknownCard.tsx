import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ReportCard } from "./ReportCard";

/** The board's questions that have no answer yet: the page says so and why, instead of drawing them empty. */
export function UnknownCard({ why, questions }: { why: string; questions: string[] }) {
  const fill = useFilledBoardText();
  return (
    <ReportCard title={fill("Not known yet")} sub={why}
      chart={<ul className="m-0 flex list-none flex-col p-0">{questions.map((question) => <li key={question} className="border-t border-line py-2.5 text-[13px] leading-[1.65] text-t2">{question}</li>)}</ul>} />
  );
}
