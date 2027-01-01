import type { ReactNode } from "react";

import { StatusBadge } from "@/components/ui/status-badge";
import { TextLink } from "@/features/fleet/hub/parts";
import { cn } from "@/lib/utils";
import type { FilledText } from "@/pages/designV2/useBoardText";

import { STEP_TEXT } from "./libraryCodes";
import { type VideoLibrary, connectedAt } from "./videoApi";

/** The platform release that has the script; its setup step puts it on a server that has an older one. */
const SCRIPT_FROM = { version: "v1.4.2", setup: "edtech-ops-setup.sh" };

/**
 * The way until the API has `library/setup/`: a person takes the two secrets from VStream to the client's own server, where a script asks for
 * them, then connects the library here. The panel never asks for them. The card shows it only while the API gives the line to run
 * (`server`) and no steps of its own; without it a client would have no way at all. To be deleted with `server` of the API.
 */
export function LibraryByHand({ library, about, create, connect, opensFeatures, featuresPath, when, fill }: {
  library: VideoLibrary; /** What the first step says of the library. */ about: ReactNode; create: ReactNode; connect: ReactNode; opensFeatures: boolean; featuresPath: string; when: (value: string) => string; fill: FilledText;
}) {
  const linked = library.library_id !== null;
  const connected = connectedAt(library);
  return (
    <ol aria-label={fill("Steps of the setup")} className="m-0 flex list-none flex-col p-0">
      <Step n={1} title={fill(STEP_TEXT.create[0])} badge={linked && <StatusBadge tone="ok" dot>{fill("Linked · state")}</StatusBadge>} action={create}>{about}</Step>
      <Step n={2} title={fill("Get the two secrets from VStream")}>
        {fill("In VStream's dashboard, open this library, make its API key and show its webhook secret. Keep them there until the next step: never write them in the panel, a chat or an email.")}
      </Step>
      <Step n={3} title={fill("Run this on the client's server")}>
        <ul className="m-0 list-disc ps-4">
          <li><WithCode text={fill("It asks for two hidden values: the library's API key, then the webhook secret. It needs a terminal: over ssh, use {command}.")} code={{ command: "ssh -t" }} /></li>
          <li>{fill("When it says ready, the values are set on the server. That does not mean that VStream accepted them.")}</li>
          <li>{fill("The site's API restarts, for about a minute: choose a quiet moment.")}</li>
          <li><WithCode text={fill("The script is on a server only after {version} is deployed there and that release's server setup ({setup}) ran once.")} code={SCRIPT_FROM} /></li>
        </ul>
        {library.server ? (
          <div className="mt-1.5">
            {/* one line, never cut inside a word: it scrolls. A click selects the whole of it (no clipboard call: decision 22) */}
            <pre dir="ltr" tabIndex={0} aria-label={fill("The line to run")} className="m-0 overflow-x-auto rounded-lg border border-line bg-soft px-3 py-2.5 text-start"><code className="select-all whitespace-pre font-mono text-[12.5px] text-t1">{library.server.command}</code></pre>
            <span className="mt-1 block text-[12px] text-t3">{fill("Click the line to select it, then copy it.")}</span>
          </div>
        ) : !linked && <span className="mt-1 block text-t3">{fill("The line appears here once the library is linked.")}</span>}
      </Step>
      <Step n={4} title={fill("Connect the library")} badge={connected && <StatusBadge tone="blue" dot>{fill("Test message asked for")}</StatusBadge>} action={connect}>
        {connected ? fill("Last asked for: {when}. This does not say that the message arrived: check it on the client's platform.", { when: when(connected) })
          : fill("After step 3: VStream then sends its messages to the client's server, and a test message is asked for.")}
      </Step>
      <Step n={5} title={fill("Switch on the feature")} action={opensFeatures && <TextLink to={featuresPath}>{fill("Features")}</TextLink>}>
        {fill("In Features, switch on VStream video and send the file to the server.")}
      </Step>
    </ol>
  );
}

/** A sentence with a command's or a file's name in it. */
function WithCode({ text, code }: { text: string; code: Record<string, string> }) {
  return text.split(/(\{\w+\})/).map((part, index) => {
    const value = code[part.slice(1, -1)];
    return value ? <code key={index} dir="ltr" className="whitespace-nowrap font-mono text-[12px] text-t2">{value}</code> : part;
  });
}

function Step({ n, title, badge, action, children }: { n: number; title: string; badge?: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <li className={cn("flex gap-3 py-3", n > 1 && "border-t border-line")}>
      <span aria-hidden="true" className="flex size-[22px] flex-none items-center justify-center rounded-full bg-soft text-[12px] font-semibold text-t2">{n}</span>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex min-h-[22px] flex-wrap items-center gap-2.5">
          <h3 className="m-0 text-[13.5px] font-medium text-t1">{title}</h3>{badge}
          {action && <span className="ms-auto flex">{action}</span>}
        </div>
        <div className="text-[12.5px] leading-[1.7] text-t3">{children}</div>
      </div>
    </li>
  );
}
