import type { PrepareRun, PrepareView } from "./prepareApi";

/** Failures after which `server-harden.sh` may have turned root login off without the panel knowing. */
const UNKNOWN_END = ["harden_lost", "harden_no_result", "timeout", "worker_error"];

/**
 * The end of the key itself, which is its own part: a line that an earlier, expired key left behind has the same
 * comment, so the comment would find that one. Short, because it is typed by hand in the provider's console.
 */
const endOfKey = (publicKey: string | undefined) => publicKey?.match(/AAAA[A-Za-z0-9+/=]+/)?.[0].slice(-12);

/**
 * The way back when the last step's session was lost: root login may be off, so "Run again" cannot log in
 * (docs/design/prepare-server.md, `harden_lost`). Open when this run reached that step; folded under `auth_refused`,
 * which is what the next try then ends with.
 */
export function RootRecovery({ view, run }: { view: PrepareView; run: PrepareRun }) {
  const end = endOfKey(view.provisioning_key?.public_key);
  const reached = UNKNOWN_END.includes(run.failure_code) && run.stages.some((stage) => stage.name === "harden");
  if (!reached && run.failure_code !== "auth_refused") return null;
  return (
    <details open={reached} className="rounded-md border border-border bg-warn-tint p-3 text-sm text-t1">
      <summary className="cursor-pointer font-medium">
        {reached ? "If running again is refused: open root login from the provider's console" : "Did an earlier try reach the last step? Open root login again"}
      </summary>
      <ol className="mt-2 list-decimal space-y-2 ps-5">
        <li>
          In the Contabo Customer Panel (<code>my.contabo.com</code>): <b>Servers &amp; Hosting</b>, then <b>VPS/VDS</b>, the three dots under{" "}
          <b>More</b> beside the server, then <b>VNC Control</b>. Note the VNC address, port and password. If VNC is off, use{" "}
          <b>Toggle VNC enabled/disabled</b> and restart the server when asked.
        </li>
        <li>
          Connect with a VNC viewer. At the Linux prompt log in as <code>root</code> with the server&apos;s password (not the VNC one). If it is
          forgotten: <b>Manage</b>, then <b>Password reset</b>.
        </li>
        <li>
          Run: <code className="break-words">rm /etc/ssh/sshd_config.d/00-hardening.conf &amp;&amp; systemctl reload ssh</code>
        </li>
        <li>
          {end ? (
            <>
              Run: <code className="break-words">grep -cF &apos;{end}&apos; /root/.ssh/authorized_keys</code> (the end of the panel&apos;s present
              key). If it prints 0, add the key line that this dialog shows after <b>Run again</b>. An older line ending{" "}
              <code className="break-words">cp-bootstrap-{view.server.label}</code> does not count.
            </>
          ) : (
            <>The panel&apos;s key has expired. Press <b>Run again</b>, make a new key, and add the line that this dialog then shows.</>
          )}
        </li>
        <li>
          Type <code>logout</code>, turn VNC off again, and press <b>Run again</b>. The last step closes root and password login again.
        </li>
      </ol>
    </details>
  );
}
