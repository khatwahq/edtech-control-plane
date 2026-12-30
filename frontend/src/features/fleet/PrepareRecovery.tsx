import type { PrepareRun } from "./prepareApi";

/** Failures after which `server-harden.sh` may have turned root login off without the panel knowing. */
const UNKNOWN_END = ["harden_lost", "harden_no_result", "timeout"];

/**
 * The way back when the last step's session was lost: root login may be off, so "Run again" cannot log in
 * (docs/design/prepare-server.md, `harden_lost`). Open when this run reached that step; folded under `auth_refused`,
 * which is what the next try then ends with.
 */
export function RootRecovery({ label, run }: { label: string; run: PrepareRun }) {
  const reached = UNKNOWN_END.includes(run.failure_code) && run.stages.some((stage) => stage.name === "harden");
  if (!reached && run.failure_code !== "auth_refused") return null;
  return (
    <details open={reached} className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-gray-800">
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
          Run: <code className="break-all">rm /etc/ssh/sshd_config.d/00-hardening.conf &amp;&amp; systemctl reload ssh</code>
        </li>
        <li>
          Run: <code className="break-all">grep -c cp-bootstrap-{label} /root/.ssh/authorized_keys</code>. If it prints 0, add the key line that
          this dialog shows after <b>Run again</b>.
        </li>
        <li>
          Type <code>logout</code>, turn VNC off again, and press <b>Run again</b>. The last step closes root and password login again.
        </li>
      </ol>
    </details>
  );
}
