/**
 * The Arabic of the deploy engine's codes, by code: the English and the meaning are in features/deployments/codes.ts, and
 * deployCodes.test.ts fails when a code there has no Arabic here.
 */
export const WARNING_AR: Record<string, string> = {
  backup_unverified_no_agent: "السيرفر ده لسه مفيش عليه برنامج مراقبة، فاللوحة مش شايفة النسخ الاحتياطية اليومية بتاعته. النشر نفسه بياخد نسخة قبل ما يغيّر أي حاجة.",
};

/** The same warning on a server's first deploy, which takes no safety copy. */
export const FIRST_NO_AGENT_AR = "السيرفر ده لسه مفيش عليه برنامج مراقبة، فاللوحة مش شايفة النسخ الاحتياطية اليومية بتاعته. ده أول نشر عليه، فمفيش نسخة بتتاخد قبله.";

export const REFUSAL_AR: Record<string, string> = {
  client_archived: "العميل مؤرشف، فمفيش نشر ليه.",
  client_suspended: "العميل موقوف، فمفيش نشر ليه لحد ما يرجع يشتغل.",
  support_ended_policy_stop: "الدعم بتاع العميل خلص، والعقد بيقول التحديثات تقف.",
  permission_denied: "معندكش صلاحية النشر للمرحلة اللي العميل فيها.",
  reader_required: "علشان تنشر لازم تقدر كمان تشوف العملاء والسيرفرات.",
  release_not_signed: "عميل Live بياخد بس إصدار اللوحة اتأكدت من توقيعه.",
  server_release_unverified: "السيرفر ما أكّدش إنه اتحقق من توقيع الإصدار. ثبّت مفتاح الإصدارات عليه قبل ما تنشر لعميل Live.",
  self_approval: "إنت اللي طلبت النشر ده. لازم حد تاني يوافق عليه.",
  dry_run_mismatch: "الخطة اللي بتوافق عليها مش بتاعة التجربة بتاعة النشر ده.",
  approver_required: "لازم حد تاني معاه صلاحية الموافقة يوافق على ده. المالك بس يقدر ينشر لوحده.",
  approver_not_eligible: "اللي وافق مبقاش يقدر يوافق على النشر ده.",
  live_gate_closed: "العميل ده متسجّل Live بس مفيش سجل إنه اتنقل لـ Live، فمينفعش يتنشر ليه. مفيش حاجة اتأكدت ولا اشتغلت.",
  reconcile_needs_live_deploy: "النشر ده بدأ قبل ما العميل يبقى Live ومكانش عليه موافقة Live، فمينفعش يتعاد. خلّصه بإيدك واطلب نشر Live جديد.",
  already_live: "العميل ده Live أصلًا.",
  golive_client_not_active: "العميل النشط بس هو اللي ينفع يبقى Live.",
  golive_no_server: "العميل مالوش سيرفر شغّال، فمينفعش يبقى Live.",
  golive_server_unproven: "فيه سيرفر للعميل ده مفيش عليه نشر متأكد منه بإصدار موقّع السيرفر نفسه اتحقق منه. انشر عليه إصدار موقّع وهو لسه UAT الأول.",
  offsite_backup_missing: "فيه سيرفر للعميل ده مفيش ليه نسخة احتياطية برّه السيرفر نجحت في آخر 26 ساعة. المالك يقدر يكمّل برضه بسبب مكتوب.",
  golive_running: "النقل لـ Live شغّال دلوقتي للعميل ده: سيرفراته بتمسح بيانات التجربة.",
  servers_changed: "سيرفرات العميل اتغيّرت وإحنا بنمسح بيانات التجربة. اطلب النقل لـ Live تاني.",
  not_requester: "اللي طلب النشر ده بس هو اللي يقدر يأكّده أو يشغّله.",
  release_not_available: "الإصدار ده مسحوب، أو مش آمن، أو تجريبي، أو اسمه مش بالشكل vX.Y.Z.",
  release_not_mirrored: "ملفات الإصدار ده لسه ما اتنسختش عندنا. انسخها الأول.",
  release_not_built_for_client: "الإصدار ده ما اتبناش للعميل ده.",
  release_not_staging_verified: "جرّب الإصدار ده على عميل التجارب الداخلي الأول.",
  above_pin: "الإصدار ده أحدث من الإصدار اللي العميل متثبّت عليه.",
  unknown_release: "الإصدار ده مش موجود.",
  server_not_of_client: "السيرفر ده مش بتاع العميل ده.",
  server_archived: "السيرفر مؤرشف أو خرج من الخدمة.",
  server_state: "السيرفر مش في الخدمة، أو مالوش عنوان.",
  host_key_not_pinned: "مفتاح SSH بتاع السيرفر لسه مش متسجّل.",
  host_hold: "عنوان السيرفر أو مفتاحه اتغيّر من أقل من ساعة. الاتصال مستني لحد ما المدة تخلص.",
  no_ssh_key: "السيرفر لسه مالوش مفتاح SSH للنشر.",
  unknown_server: "السيرفر ده مش موجود.",
  invalid_servers: "اختار من سيرفر لـ 10 سيرفرات مختلفة.",
  version_unknown: "اللوحة مش عارفة السيرفر ده عليه أنهي إصدار. سجّل الإصدار اللي عليه الأول.",
  same_version: "السيرفر عليه الإصدار ده أصلًا، ومفيش نسخة جديدة مقبولة منه للعميل.",
  downgrade: "السيرفر عليه إصدار أحدث. مينفعش ننشر إصدار أقدم.",
  server_down: "المراقبة من برّه بتقول إن السيرفر واقع.",
  backup_stale: "السيرفر مفيش ليه نسخة احتياطية يومية نجحت في آخر 26 ساعة.",
  features_file_not_confirmed: "الإصدار ده فيه مزايا مقفولة، والعميل مالوش ملف مزايا متأكد منه فاضل فيه 10 أيام أو أكتر.",
  owner_required: "المالك بس يقدر يعمل ده: ينشر على سيرفر جديد بملف المزايا بتاعه، أو ينشر لعميل Live من غير شخص تاني، أو ينقل لـ Live من غير نسخة احتياطية قريبة برّه السيرفر.",
  first_gated_not_needed: "الإصدار ده مفيهوش مزايا مقفولة، فأول نشر مش محتاج ملف مزايا. اطلب نشر عادي.",
  not_fresh: "السيرفر ده مش جديد: عليه أو كان عليه أو اتبعتله إصدار أو ملف مزايا، أو التجربة ما قالتش إنه جديد. أول نشر بملف المزايا للسيرفر اللي عمره ما شغّل إصدار بس. استخدم النشر العادي، وملف المزايا هيتبعت بعده زي المعتاد.",
  first_gated_file_not_shippable: "العميل مالوش ملف مزايا ينفع يتبعت مع أول نشر: لازم أحدث ملف يكون موقّع بالمفتاح الحالي، وما فشلش ولا جه بعده غيره، ومش ملف إيقاف، وفاضل فيه 10 أيام أو أكتر.",
  client_busy: "فيه نشر تاني شغّال للعميل ده دلوقتي.",
  server_busy: "فيه نشر تاني شغّال على السيرفر ده دلوقتي.",
  wrong_state: "النشر ده مبقاش في الخطوة دي. الصفحة اتحدّثت.",
  expired: "التجربة فات عليها أكتر من 30 دقيقة. اطلب النشر تاني.",
  confirmation_mismatch: "اكتب الرابط المختصر للعميل بالظبط علشان تأكّد.",
  reconcile_busy: "فيه مراجعة شغّالة للنشر ده دلوقتي.",
  not_found: "النشر أو العميل أو الإصدار ده مبقاش موجود.",
  requester_inactive: "حساب اللي طلب النشر مبقاش شغّال، فالنشر ما بدأش.",
  requester_not_enrolled: "اللي طلب النشر مش مفعّل تطبيق المصادقة، فالنشر ما بدأش.",
  requester_session_ended: "اللي طلب النشر خرج من حسابه أو سابه فترة قبل ما النشر يبدأ، فما بدأش.",
  approval_missing: "النشر مكانش عليه موافقة لما جه وقته، فما بدأش.",
  worker_error: "البرنامج اللي بينفّذ وقف بسبب خطأ. مش هنفترض أي حاجة عن اللي حصل.",
  not_ssh_worker: "النشر اتبعت للمنفّذ الغلط. مفيش حاجة اشتغلت.",
  server_not_found: "السيرفر مبقاش موجود.",
  address_not_public: "عنوان السيرفر مش عنوان عام.",
  no_key: "السيرفر مالوش مفتاح SSH ينفع يستخدم.",
  bootstrap_key_expired: "مفتاح التجهيز المؤقت بتاع السيرفر خلصت مدته.",
  host_key_unknown: "مفتاح SSH بتاع السيرفر مش متسجّل.",
  host_key_mismatch: "السيرفر قدّم مفتاح SSH غير المتسجّل عندنا. مفيش حاجة اشتغلت، وطلع تنبيه.",
  release_not_found: "الإصدار مبقاش موجود.",
  release_not_deployable: "الإصدار مبقاش ينفع يتنشر.",
  invalid_version: "اسم الإصدار مش بالشكل vX.Y.Z.",
  release_json_mismatch: "ملف الإصدار المتخزّن عندنا مش مطابق لبصمته، فما اتبعتش. مفيش حاجة اشتغلت.",
  invalid_slug: "الرابط المختصر للعميل ماينفعش لأمر السيرفر.",
  invalid_domain: "دومين العميل ماينفعش لأمر السيرفر.",
  invalid_command: "أمر السيرفر مكانش صح.",
  invalid_mode: "أمر السيرفر مكانش صح.",
  invalid_password: "ما قدرناش نوصّل للسيرفر كلمة سر مخزن الملفات.",
  key_unreadable: "ما قدرناش نقرا مفتاح SSH بتاع السيرفر.",
  job_not_found: "المنفّذ ما لقاش المهمة اللي اتطلبت منه.",
  values_changed: "قيم اللوحة نفسها اتغيّرت بعد ما التحديث اتأكد.",
  bad_key: "مفتاح SSH بتاع السيرفر ما نفعش.",
  auth_refused: "السيرفر رفض مفتاح SSH.",
  timeout: "السيرفر ما ردّش في الوقت.",
  unreachable: "ما قدرناش نوصل للسيرفر.",
};

export const REGISTRY_AR: Record<string, string> = {
  not_ssh_worker: "النشر اتبعت للمنفّذ الغلط",
  not_configured: "مخزن الملفات مش متظبّط",
  auth_dir_missing: "المكان اللي فيه كلمات سر المخزن مش موجود",
  invalid_slug: "الرابط المختصر للعميل ماينفعش اسم حساب في المخزن",
  reserved_slug: "الرابط المختصر للعميل محجوز",
  client_not_found: "العميل مبقاش موجود",
  login_not_ready: "المخزن ما قبلش كلمة السر الجديدة في الوقت",
  revoke_not_confirmed: "المخزن ما أكّدش إن كلمة السر اتلغت",
  base_config_invalid: "إعدادات المخزن مش صح",
};

/** The Arabic of a code, or undefined when this build has none (the English then says it, with the code in it). */
export function deployCodeAr(code: string): string | undefined {
  if (Object.hasOwn(REFUSAL_AR, code)) return REFUSAL_AR[code];
  if (Object.hasOwn(RESULT_AR, code)) return RESULT_AR[code];
  const registry = code.startsWith("registry_") ? code.slice("registry_".length) : "";
  if (Object.hasOwn(REGISTRY_AR, registry)) return `مخزن الملفات رفض قبل ما أي حاجة تشتغل: ${REGISTRY_AR[registry]}.`;
  const rerun = code.startsWith("rerun_") ? code.slice("rerun_".length) : "";
  if (Object.hasOwn(MAPPED_AR, rerun)) return `اتحسم بمراجعة اتعادت: ${MAPPED_AR[rerun]}.`;
  return undefined;
}

/** deploy.sh's results (codes.ts RESULT_TEXT). */
export const RESULT_AR: Record<string, string> = {
  dry_run_ok: "التجربة عدّت: خطة النشر تحت.",
  deployed: "الإصدار اتركّب.",
  unchanged: "الإصدار كان شغّال أصلًا. اتأكدنا منه ومفيش حاجة اتبدّلت.",
  updated_images: "نفس الإصدار شغّال بنسخة الموقع ولوحة التحكم اللي اتبنت من جديد للعميل: اتحمّلت واشتغلت.",
  rebuild_images_unchanged: "التجربة بتقول مفيش حاجة هتتغيّر: السيرفر عليه أصلًا نسخة الموقع ولوحة التحكم الجديدة.",
  deploy_script_too_old: "التجربة ما قالتش أنهي ملفات هتتغيّر. برنامج النشر على السيرفر ده قديم ومش بيشوف النسخ اللي اتبنت من جديد. شغّل تجهيز v1.3.0 تاني، أو يبقى السيرفر عليه النسخ دي أصلًا.",
  rebuild_not_delivered: "برنامج النشر قال مفيش تغيير، يعني النسخة الجديدة ما وصلتش. البرنامج على السيرفر ده قديم. شغّل تجهيز v1.3.0 تاني، أو يبقى السيرفر عليه النسخ دي أصلًا.",
  same_version_check: "الإصدار الموقّع فيه نسخة من البرنامج غير اللي شغّالة (exit 11). مفيش حاجة اتغيّرت. قول للمطوّر.",
  lock_busy: "فيه نشر تاني كان ماسك السيرفر (exit 3). مفيش حاجة اتغيّرت.",
  bad_arguments: "برنامج النشر رفض الأمر (exit 2، غلطة في اللوحة). مفيش حاجة اتغيّرت.",
  preflight: "فحص ما قبل النشر على السيرفر فشل (exit 4). مفيش حاجة اتغيّرت.",
  backup: "النسخة الاحتياطية اللي قبل النشر فشلت (exit 10). مفيش حاجة اتغيّرت.",
  images: "ملفات الإصدار أو كلمة سر المخزن فيها مشكلة (exit 11). مفيش حاجة اتغيّرت.",
  pre_switch_check: "قاعدة البيانات أو Redis أو فحص البرنامج فشل قبل التبديل (exit 12). مفيش حاجة اتغيّرت.",
  migration_gate: "فحص تغييرات قاعدة البيانات وقّف الإصدار (exit 13). قاعدة البيانات ما اتغيّرتش.",
  migrate: "تغيير قاعدة البيانات فشل (exit 14). النسخة القديمة لسه شغّالة، وممكن يكون جزء متوافق من التغييرات اتطبّق.",
  features_gate: "فحص المزايا رفض الإصدار (exit 15). مفيش حاجة اتغيّرت.",
  rolled_back: "النسخة الجديدة ما عدّتش الفحص فرجعنا للي قبلها (exit 20). النسخة القديمة شغّالة.",
  rollback_failed: "الرجوع فشل، أو مكانش فيه نسخة قبلها (exit 21). مش معروف إيه اللي شغّال: لازم حد يبص عليه.",
  dispatcher_refused: "السيرفر رفض الأمر (exit 126). مفيش حاجة اتغيّرت.",
  interrupted: "النشر اتقطع قبل التبديل (exit 130). مفيش حاجة اتغيّرت.",
  interrupted_after_switch: "النشر اتقطع بعد التبديل (exit 130). مش معروف إيه اللي شغّال لحد ما نراجعه.",
  lost: "الاتصال بالسيرفر اتقطع. مش معروف إيه اللي شغّال لحد ما نراجعه.",
  no_result: "مفيش نتيجة رجعت. مش معروف إيه اللي شغّال لحد ما نراجعه.",
  result_disagrees: "نتيجة برنامج النشر مش متفقة مع كود الخروج. مش معروف إيه اللي شغّال لحد ما نراجعه.",
  unexpected_exit: "برنامج النشر خلص بكود مش متوقّع. مش معروف إيه اللي شغّال لحد ما نراجعه.",
  worker_error: "البرنامج اللي بينفّذ وقف بسبب خطأ. مش هنفترض أي حاجة عن اللي حصل.",
  unfinished_switch: "التجربة لقت تبديل قديم ما كملش. راجع النشر ده الأول قبل ما تعمل واحد جديد.",
  succeeded_unrecorded: "اتراجع: السيرفر بيقول إن عليه الإصدار المطلوب، وثابت عليه.",
  not_switched_or_rolled_back: "اتراجع: السيرفر بيقول إن عليه النسخة اللي قبلها (ما اتبدّلش، أو رجع).",
};

/** What a reconcile's re-run settled (codes.ts MAPPED_STATE_TEXT). */
export const MAPPED_AR: Record<string, string> = {
  succeeded: "اتركّب",
  succeeded_with_warning: "اتركّب مع تحذير",
  unchanged: "كان شغّال أصلًا",
  failed_nothing_changed: "فشل ومفيش حاجة اتغيّرت",
  blocked_by_migration_gate: "وقف عند فحص قاعدة البيانات",
  failed_after_migrate: "فشل بعد تغيير قاعدة البيانات",
  rolled_back: "رجع للي قبله",
  needs_human: "محتاج حد يبص عليه",
  unknown: "مش معروف",
};

/** What each state means and what happens next (codes.ts STATE_INFO). */
export const STATE_AR: Record<string, string> = {
  dry_running: "الفحص الأولي عدّى. التجربة شغّالة على السيرفر ومش بتغيّر حاجة.",
  awaiting_confirmation: "التجربة عدّت. أكّد خلال 30 دقيقة منها، وإلا النشر بينتهي.",
  approved: "اتأكد. ابدأ النشر خلال نفس الـ 30 دقيقة.",
  queued: "النشر في الدور ومستني يبدأ.",
  running: "النشر شغّال على السيرفر. كل خطوة بتظهر أول ما توصل.",
  verifying: "النشر خلص. اللوحة بتستنى لحد 10 دقايق إن السيرفر يقول إنه على الإصدار المطلوب.",
  unknown: "مفيش حاجة بتأكّد إيه اللي شغّال على السيرفر. اللوحة بتتابع، وتقدر تراجعه.",
  needs_human: "مش واضح إيه اللي شغّال على السيرفر. بص عليه (BREAK_GLASS.md §3)، أو راجعه من هنا.",
  dry_run_failed: "التجربة ما عدّتش. مفيش حاجة اتغيّرت على السيرفر.",
  cancelled: "اتلغى قبل ما يبدأ. مفيش حاجة اتغيّرت على السيرفر.",
  expired: "ما اتأكدش أو ما بدأش خلال 30 دقيقة من التجربة. مفيش حاجة اتغيّرت على السيرفر.",
  failed_nothing_changed: "النشر وقف قبل التبديل. السيرفر على نفس النسخة اللي كان عليها.",
  blocked_by_migration_gate: "فحص تغييرات قاعدة البيانات وقّف الإصدار. مفيش حاجة اتغيّرت ولا اتبدّلت.",
  failed_after_migrate: "تغيير قاعدة البيانات فشل. النسخة القديمة شغّالة، وممكن يكون جزء متوافق من التغييرات اتطبّق.",
  verified: "اتركّب واتأكدنا: السيرفر بيقول إنه على الإصدار الجديد.",
  verified_rolled_back: "النسخة الجديدة فشلت ورجعنا. السيرفر بيقول إنه على النسخة اللي قبلها.",
  degraded: "النشر خلص، بس السيرفر ما قالش إنه على الإصدار المطلوب خلال 10 دقايق.",
  reconciled: "اتحسم من كلام السيرفر نفسه، أو بمراجعة اتعادت.",
  closed: "تجربة المراجعة دي ما لقتش حاجة تتعاد، فاتقفلت باللي السيرفر قاله.",
};

/** deploy.sh's steps and how each ended (codes.ts STEP_LABELS, STEP_STATUS_TEXT). */
export const STEP_AR: Record<string, string> = {
  arguments: "قراية الأمر",
  dispatch: "استلام الأمر",
  preflight: "فحص ما قبل النشر",
  lock: "حجز السيرفر للنشر",
  recover: "إصلاح تبديل ما كملش",
  recover_verify: "التأكد من الإصلاح",
  images: "تحميل ملفات الإصدار",
  unchanged: "شغّال أصلًا",
  backup: "نسخة احتياطية قبل النشر",
  verify_images: "التأكد من الملفات",
  dependencies: "قاعدة البيانات، Redis",
  check_deploy: "فحص البرنامج",
  migration_gate: "فحص تغييرات قاعدة البيانات",
  features_gate: "فحص المزايا",
  migrate: "تغيير قاعدة البيانات",
  switch: "التبديل للنسخة الجديدة",
  verify: "التأكد إنها شغّالة",
  rollback: "الرجوع للنسخة اللي قبلها",
  rollback_verify: "التأكد من الرجوع",
  prune: "مسح الملفات القديمة",
  registry_logout: "الخروج من مخزن الملفات",
  same_version_check: "التأكد إن البرنامج نفسه ما اتغيّرش",
  update_images: "تشغيل النسخ الجديدة",
  other: "خطوة تانية",
};
export const STEP_STATUS_AR: Record<string, string> = { ok: "تمام", failed: "فشلت", planned: "في الخطة", warning: "تحذير", skipped: "اتخطّت", rejected: "اترفضت", other: "غير كده" };
