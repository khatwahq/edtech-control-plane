/** The wizard's 12 steps, and the optional video one (no board), in words (boards "Wizard", Screens 5 to 9 and 49): the list's line, the heading, what happens and what the person does. */
export interface StepWords { name: string; line: string; title: string; happens: string; /** Empty when the step asks for nothing. */ todo: string }

export const STEP_WORDS: Record<string, StepWords> = {
  client: { name: "Client details", line: "Name, owner and WhatsApp.", title: "Client details", happens: "The panel keeps the client's name, domain and the people you talk to. Every later step uses them.", todo: "Check the name and the domain, and add at least one contact with a phone or an email." },
  contract: { name: "Contract", line: "Dates, plan and price.", title: "Contract", happens: "The contract says what the client pays and until when. Invoices and support follow it.", todo: "Record the contract in the client's Money tab, then come back." },
  payment: { name: "First payment", line: "What the client paid first.", title: "First payment", happens: "The first payment shows that the client really started.", todo: "Record it in the client's Money tab. You can continue without it." },
  server: { name: "Create server · section", line: "Provider, plan and address.", title: "Create server · section", happens: "The panel needs a record of the client's server: where it is and its address.", todo: "Create the record here. Its address is set by someone who may change server addresses." },
  server_setup: { name: "Server set up by Contabo", line: "Contabo builds the server.", title: "Server set up by Contabo", happens: "Contabo builds the server. The panel only reads Contabo: it cannot order, build or reinstall a server from here.", todo: "Order the server on Contabo's own site, with Ubuntu 24.04. The panel then checks that Contabo shows a running server with this address." },
  server_confirm: { name: "Confirm the server", line: "The panel reads its fingerprint.", title: "Confirm this is your server", happens: "The panel connects to the server and reads its fingerprint (host key), without logging in. You confirm it once, and the panel warns you if it ever changes.", todo: "Compare the fingerprint with what Contabo's console shows, then confirm it." },
  domain: { name: "Domain & Cloudflare", line: "Connect the client domain.", title: "Domain and Cloudflare", happens: "The client's four addresses must point at the server. When the domain is on the company Cloudflare account, the panel can do it.", todo: "Type the domain, add it to Cloudflare and write the records. If it was bought somewhere else, change its two nameservers there once." },
  video: { name: "Video library", line: "The client's own video library.", title: "Video library (VStream)", happens: "The client's videos live in a library of their own at VStream, protected and open only to the client's sites.", todo: "Create the library from the client's Platform tab. The rest of its steps come after the first deploy. You can skip this step: the client's videos then stay on their own server." },
  team_access: { name: "Team access · section", line: "Who can log in in an emergency.", title: "Who can log in to the servers", happens: "The people on the Server access list can log in to this server once it is prepared, with their own keys. It is the same list for every client. The panel never sees anyone's private key.", todo: "Make sure at least one person is on the list. Prepare does not start while it is empty." },
  recovery_key: { name: "Company recovery key", line: "One for the company. It is added by itself.", title: "Company recovery key", happens: "It is a lock that only the company's owners can open. They keep its key offline, and the panel itself cannot open it.", todo: "" },
  prepare: { name: "Prepare", line: "The panel sets the server up.", title: "Prepare the server", happens: "The panel logs in once and sets up the base system, Docker, the deploy user and the folders. Then it removes its own way in.", todo: "Start it and wait. You can close the page: the work keeps going." },
  brand: { name: "Brand", line: "Logo and colours.", title: "Brand", happens: "The platform is built with the client's name, colours, fonts, logo and contact details.", todo: "Fill in the form and finish it. You can save and come back." },
  deploy: { name: "First deploy", line: "Put the platform live.", title: "First deploy", happens: "The panel puts a release of the platform on the prepared server and checks that it answers.", todo: "Start it from Deployments when every step before it is done." },
};

/** What a step's check found (backend onboarding.readiness and the apps that answer for it). */
const CODES: Record<string, string> = {
  contact_recorded: "A contact is recorded.", contact_missing: "No contact with a phone or an email yet.",
  contract_recorded: "A running contract is recorded.", contract_ended: "The recorded contract has ended.", contract_missing: "No contract yet.",
  payment_recorded: "A payment is recorded.", payment_refunded: "Every payment was given back.", payment_missing: "No payment yet.",
  server_recorded: "The server and its address are recorded.", server_missing: "The client has no server yet.", address_missing: "The server has no address yet.",
  host_key_recorded: "The fingerprint is confirmed.", host_key_missing: "The fingerprint is not confirmed yet.",
  provider_not_configured: "The panel is not connected to Contabo, so it cannot check this.", provider_never_read: "The panel has not read Contabo yet.", provider_ambiguous: "Contabo shows more than one server with this address.",
  provider_not_found: "Contabo shows no server with this address.", provider_cancel_scheduled: "Contabo says this server is cancelled.", provider_not_running: "Contabo says this server is not running.", provider_os_not_linux: "This server does not run Linux.", provider_matched: "Contabo shows this server, running.",
  domain_missing: "The client has no domain yet.", dns_external: "The domain is not on the company Cloudflare account. Check its records by hand.", dns_points_to_other_server: "The records point at another server.", dns_step_running: "Cloudflare is being updated now.", dns_step_failed: "The last Cloudflare step failed.",
  zone_not_active: "Waiting for the domain's nameservers to change.", dns_snapshot_stale: "The records were not checked lately.", dns_api_proxied: "The records are right, but large uploads would fail through Cloudflare.", dns_pointed: "The four addresses point at the server.", dns_waiting_for_server: "Confirm the server first: the records need its address and its fingerprint.", dns_records_incomplete: "Some of the four addresses are missing.",
  library_linked: "The client's library is linked.", library_missing: "The client has no library yet. You can continue without it.",
  access_key_listed: "At least one person is on the list.", access_key_missing: "No one is on the list yet.",
  recovery_key_set: "The company recovery key is set. Prepare adds it to the server by itself; there is nothing to do here.",
  recovery_key_invalid: "The company recovery key is set, but it is not a valid key. It is put right once on the panel's own server, not for this client, by whoever looks after that server.",
  recovery_key_missing: "The company recovery key is not set yet. It is set once for the whole company, not for this client: whoever looks after the panel's own server puts it there. After that it is added to every server by itself.",
  server_in_service: "The server is in service.", prepared: "The server is prepared.", prepared_key_left: "Prepared, but the panel's setup key is still on the server.", ready_to_prepare: "Ready to prepare.", prepare_in_progress: "Prepare is running or waiting for you.",
  brand_finished: "The brand is finished.", brand_unfinished: "The brand is not finished yet.",
  release_running: "A release is running on the server.", ready_to_deploy: "Ready for the first deploy.", ready_with_features_file: "Ready, with the client's features file.", client_busy: "Another deploy of this client is running.", server_busy: "Something else is running on this server.", no_release: "No release is ready to deploy.", release_not_built_for_client: "No release was built with this client's brand yet.", features_file_not_confirmed: "The server does not have the client's features file yet.",
  address_not_public: "The server's address is not a public one.", host_key_duplicate: "Another server has the same fingerprint.",
  no_address: "The server has no address yet.", no_client: "The server is not assigned to a client yet.", no_provisioning_key: "The panel's setup key for this server was not made yet.", provisioning_key_expired: "The panel's setup key for this server has expired.",
  no_edtech_ops_key: "The panel's deploy key for this server was not made yet.", no_usable_release: "No release can prepare a server yet.", no_server_scripts: "No release can prepare a server yet.", not_configured: "The panel's own address is not set, so it cannot prepare a server.", server_state: "This server is past this step.",
  hidden: "Your role may not see this.", not_checked: "The panel cannot check this step yet.",
};
const BY_STATUS = { ok: "Done.", blocked: "Something this step needs is still missing.", warn: "This step is not finished.", off: "The panel cannot check this step yet." } as const;

/** The refusals of the server steps, in words; null for one that is not known here. */
const REFUSED: Record<string, string> = {
  confirmation_mismatch: "The name you typed is not the server's name.", fingerprint_mismatch: "The fingerprint changed while you were looking at it. Read it again.", host_hold: "The one-hour wait is still running.", host_key_changed: "The confirmed fingerprint changed meanwhile. Start again.",
  owner_required: "Only an Owner can do this. After an account recovery an Owner has to wait too.", unknown_release: "That release cannot set a server up any more. Choose another.", wrong_state: "Something changed meanwhile. The page shows where it stands now.",
  step_up_required: "It needs your code. Try again.", server_archived: "This server is archived.",
  client_changed: "The server now belongs to another client. Stop this, then start a new prepare.",
  // what the steps after the setup need, asked before the run starts
  keys_ready: "This server already has both keys.",
  no_access_key: "Add at least one person's SSH key to Server access first.",
  no_recovery_key: "Set the company recovery key first: the server's secrets are sealed to it.",
  second_server: "This client has one domain only; a staging server needs a domain of its own.",
  slug_length: "The client's short name must have 3 to 40 characters: it names the app folder.",
  no_domain: "Record the client's domain first: the app's addresses are made from it.",
  domain_not_apex: "The client's domain must be the main one, without www., api. or dashboard.",
  endpoints_not_configured: "The panel's own registry host and hooks address are not set.",
  no_features_key: "The panel has no signing key: the app could not check its features file.",
  address_not_ipv4: "The sites step needs the server's IPv4 address.",
  no_contact_email: "The contact address for certificates (ACME_CONTACT_EMAIL) is not set.",
};
export const refusalWords = (code: string | undefined): string | null => (code === undefined ? null : Object.hasOwn(REFUSED, code) ? REFUSED[code]! : Object.hasOwn(DOMAIN, code) ? DOMAIN[code]! : Object.hasOwn(CODES, code) ? CODES[code]! : null);
export const ALL_REFUSALS = () => [...Object.values(REFUSED), ...Object.values(DOMAIN)];
export const DOMAIN_CODES = () => Object.keys(DOMAIN);

/** The domain step: how the last Cloudflare step ended, what a request was refused for, and what stops going through Cloudflare. */
const DOMAIN: Record<string, string> = {
  cloudflare_disabled: "Cloudflare is not connected yet", no_domain: "The client has no domain yet.", panel_domain: "The panel itself uses this domain.", domain_changed: "The client's domain changed meanwhile. Start this step again.", busy: "A step is still running. Wait for it to finish.",
  no_zone: "Add the domain to Cloudflare first.", server_unknown: "The client has no set-up server with a public address.", server_address: "The server has no public address.", panel_host: "This server is the panel's own, so it cannot go through Cloudflare.",
  min_release_unset: "No platform release is marked as ready for Cloudflare yet.", version_unknown: "The server has not reported its version lately.", release_too_old: "The server runs a release that is too old for this.", real_ip_unconfirmed: "An Owner has not confirmed the server's nginx yet.",
  label_mismatch: "The name you typed is not the server's name.", owner_only: "Only an Owner can do this. After an account recovery an Owner has to wait too.", permission_denied: "You do not have the permission to do this.", invalid_domain: "Type only the domain name, like name.com", stale_version: "Someone else changed this client meanwhile. Reload the page.", domain_taken: "Another client already has this domain.",
  needs_confirmation: "Some names already have another record. Look at them below and try again.", needs_zone_confirmation: "The SSL mode belongs to the whole domain. Confirm it below and try again.",
  timeout: "The step took too long and was stopped. Try again.", worker_error: "The step stopped with an error. Try again.", network: "Cloudflare could not be reached. Try again.", rate_limited: "Cloudflare refused for now: too many requests. Try again later.",
  unauthorized: "Cloudflare refused the panel's access. An Owner has to check the company account's connection.", rejected: "Cloudflare refused this change.", bad_response: "Cloudflare answered something unexpected. Try again.",
};
export const domainWords = (code: string): string => (code === "not_configured" ? DOMAIN.cloudflare_disabled! : Object.hasOwn(DOMAIN, code) ? DOMAIN[code]! : Object.hasOwn(CODES, code) ? CODES[code]! : "The last Cloudflare step failed.");

/** Who may see where a step stands, by step: said in place of a bare refusal. */
const WHO: Record<string, string> = {
  contract: "Only someone who may read the client's money sees where this stands.", payment: "Only someone who may read the client's money sees where this stands.", server_setup: "Only someone who may read what Contabo reports sees where this stands.",
  domain: "Only someone who may read clients sees where this stands.", video: "Only someone who may see the video libraries sees where this stands.", prepare: "Only an Owner sees where this stands.", deploy: "Only someone who may deploy to this client sees where this stands.",
};

/** One sentence for a check; a code the panel does not know yet still says where the step stands. */
export const checkWords = (code: string, status: keyof typeof BY_STATUS, step = ""): string => (code === "hidden" && Object.hasOwn(WHO, step) ? WHO[step]! : Object.hasOwn(CODES, code) ? CODES[code]! : BY_STATUS[status]);
export const ALL_CHECK_WORDS = [...Object.values(CODES), ...Object.values(BY_STATUS), ...Object.values(WHO)];

/** The server's own rule in short, to answer while typing; the server checks again. */
export const looksLikeDomain = (value: string) => value.length <= 253 && /^(?!.*\.\d+$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$/.test(value);
