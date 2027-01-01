/** Arabic of a live client's deployment: its confirmation, the second person and the refusals (features/deployments). */
export const LIVE_DEPLOY_AR: Record<string, string> = {
  "This is a live site.": "ده موقع لايف.",
  "The run changes what {client}'s users see.": "التشغيل هيغيّر اللي مستخدمين {client} شايفينه.",
  "After the dry-run a second person approves it, or an Owner writes why they deploy alone. Only then can the run start.":
    "بعد التجربة، شخص تاني بيوافق، أو المالك بيكتب ليه بينشر لوحده. بعدها بس التشغيل يقدر يبدأ.",
  "A live client also needs a release whose signature the panel checked.": "والعميل اللايف محتاج كمان إصدار اللوحة اتأكدت من توقيعه.",

  // the confirmation
  "Who approves it?": "مين هيوافق عليه؟",
  "Wait for a second person": "استنى موافقة شخص تاني",
  "Another person who may approve live deployments checks it first. Then you start the run.":
    "شخص تاني معاه صلاحية الموافقة على النشر اللايف بيراجعه الأول، وبعدها إنت تبدأ التشغيل.",
  "Deploy alone, as an Owner": "انشر لوحدك كمالك",
  "Nobody else checks it. You write why, and a critical alert is raised.": "محدش تاني هيراجعه. هتكتب السبب، وهيطلع تنبيه حرج.",
  "Another person must approve it after you confirm. Only an Owner may deploy to a live client alone.":
    "بعد ما تأكد، لازم شخص تاني يوافق. المالك بس هو اللي يقدر ينشر لعميل لايف لوحده.",
  "Nobody else can approve this now, so it can only go without a second person. Write why.":
    "مفيش حد تاني يقدر يوافق دلوقتي، فمش هينفع غير من غير شخص تاني. اكتب السبب.",
  "Why without a second person": "ليه من غير شخص تاني",
  "Kept with the deployment. A critical alert says that an Owner deployed alone.": "بيتحفظ مع النشر. وتنبيه حرج هيقول إن المالك نشر لوحده.",
  "Type {slug} to confirm": "اكتب {slug} للتأكيد",
  "The client's slug, exactly. Confirming asks for a fresh code.": "معرّف العميل بالظبط. التأكيد بيطلب كود جديد.",
  "Confirm without a second person": "أكّد من غير شخص تاني",
  "Confirm and wait for approval": "أكّد واستنى الموافقة",
  "Confirmed. Another person must approve it before you can start the run.": "اتأكد. لازم شخص تاني يوافق قبل ما تقدر تبدأ التشغيل.",
  "Confirmed. Start the run when you are ready.": "اتأكد. ابدأ التشغيل لما تكون جاهز.",

  // the second person
  "Second person": "الشخص التاني",
  "Confirmed. It waits for a second person.": "اتأكد، ومستني موافقة شخص تاني.",
  "Anybody else who may approve live deployments can do it, unless one of you invited the other, or you gave them that permission, in the last 30 days.":
    "أي حد تاني معاه صلاحية الموافقة على النشر اللايف يقدر يوافق، إلا لو حد فيكم دعا التاني، أو إنت اديته الصلاحية دي، في آخر 30 يوم.",
  "The panel does not tell them: send them the link of this page. After the approval, you start the run here.":
    "اللوحة مش بتبلّغهم: ابعتلهم لينك الصفحة دي. بعد الموافقة، إنت اللي بتبدأ التشغيل من هنا.",
  "To deploy alone instead, cancel this one and request it again.": "لو عايز تنشر لوحدك، الغي ده واطلبه تاني.",
  "You do not hold the permission to approve live deployments. After the approval, {name} starts the run.":
    "معندكش صلاحية الموافقة على النشر اللايف. بعد الموافقة، {name} هو اللي بيبدأ التشغيل.",
  "What you approve": "اللي هتوافق عليه",
  "Asked by · section": "اللي طلبه",
  "Live client · section": "العميل اللايف",
  "Release": "الإصدار", "Server": "السيرفر", "Reason": "السبب",
  "Read the dry-run above first: you approve that plan and this version only.": "اقرا التجربة اللي فوق الأول: موافقتك على الخطة دي والإصدار ده بس.",
  "Type {slug} to approve": "اكتب {slug} للموافقة",
  "The client's slug, exactly. Approving asks for a fresh code.": "معرّف العميل بالظبط. الموافقة بتطلب كود جديد.",
  "Approve this deployment": "وافق على النشر ده",
  "Approved. The person who asked can start the run now.": "تمت الموافقة. اللي طلبه يقدر يبدأ التشغيل دلوقتي.",
  "Approved by {name}.": "وافق عليه {name}.",
  "The person who approves must stay signed in too, until the run starts. Keep the panel open until then.":
    "اللي بيوافق لازم يفضل مسجّل دخوله هو كمان لحد ما التشغيل يبدأ. خليك فاتح اللوحة لحد ما يبدأ.",

  // an approval that stopped counting
  "The approval stopped counting before the run started, so nothing ran. Request it again.": "الموافقة مبقتش محسوبة قبل ما التشغيل يبدأ، فمفيش حاجة اشتغلت. اطلبه تاني.",
  "Open {client}'s deployments": "افتح النشر بتاع {client}",

  // the refusals (features/deployments/logic.ts LIVE_ERRORS, and codes.ts REFUSAL_TEXT)
  "Nobody else can approve this now, and only an Owner may deploy to a live client alone. Ask an Owner to request it.":
    "مفيش حد تاني يقدر يوافق دلوقتي، والمالك بس هو اللي ينشر لعميل لايف لوحده. اطلب من المالك إنه يطلبه.",
  "Only an Owner may deploy to a live client without a second person.": "المالك بس هو اللي ينشر لعميل لايف من غير شخص تاني.",
  "You do not hold the permission to approve live deployments, or the requester lost the permission to deploy.":
    "معندكش صلاحية الموافقة على النشر اللايف، أو اللي طلبه مبقاش معاه صلاحية النشر.",
  "You cannot approve this person's deployment: one of you invited the other, or they gave you the approval permission, in the last 30 days.":
    "مينفعش توافق على النشر بتاع الشخص ده: حد فيكم دعا التاني، أو هو اداك صلاحية الموافقة، في آخر 30 يوم.",
  "Nobody has approved this deployment yet.": "لسه محدش وافق على النشر ده.",
  "You are no longer an Owner, so you cannot deploy alone. Cancel this one and request it again.":
    "إنت مبقتش مالك، فمش هينفع تنشر لوحدك. الغي ده واطلبه تاني.",
  "The approval no longer counts: the approver signed out or may no longer approve. Cancel this one and request it again.":
    "الموافقة مبقتش محسوبة: اللي وافق خرج من حسابه أو مبقاش يقدر يوافق. الغي ده واطلبه تاني.",
  "Somebody else can approve now, or you are no longer an Owner, so it cannot go alone. Cancel this one and request it again.":
    "بقى فيه حد تاني يقدر يوافق، أو إنت مبقتش مالك، فمش هينفع من غير شخص تاني. الغي ده واطلبه تاني.",
  "The server did not confirm that it checked the signed release: pin the release key on it before deploying to a live client.":
    "السيرفر مأكدش إنه راجع الإصدار الموقّع: ثبّت مفتاح الإصدارات عليه قبل ما تنشر لعميل لايف.",
  "This client is marked live but has no go-live record, so it cannot be deployed to. Nothing is confirmed or run.":
    "العميل ده متعلّم لايف بس ملوش سجل انتقال للايف، فمينفعش يتنشر له. مفيش حاجة اتأكدت ولا اشتغلت.",
  "You asked for this deployment. Another person must approve it.": "إنت اللي طلبت النشر ده. لازم شخص تاني يوافق عليه.",
  "The plan you approve is not this deployment's dry-run.": "الخطة اللي بتوافق عليها مش تجربة النشر ده.",
  "This deployment is no longer at that step. The page has been refreshed.": "النشر ده مبقاش في الخطوة دي. الصفحة اتحدّثت.",
  "The dry-run is more than 30 minutes old. Request the deployment again.": "التجربة عدّى عليها أكتر من 30 دقيقة. اطلب النشر تاني.",
  "Type the client's slug exactly to confirm.": "اكتب معرّف العميل بالظبط للتأكيد.",
  "Only the person who requested this deployment may confirm it or start its run.": "اللي طلب النشر بس هو اللي يقدر يأكده أو يبدأ تشغيله.",
};
