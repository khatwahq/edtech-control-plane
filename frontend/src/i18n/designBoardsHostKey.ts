/** Arabic of a server's address and host key: the sheet that sets them, the hold it may start, and the revert. */
export const HOST_KEY_AR: Record<string, string> = {
  "Set address and host key": "حدّد العنوان والبصمة", "Set the address and host key of {name}": "حدّد عنوان وبصمة {name}", "The fingerprint is public; no key is ever entered or shown here.": "البصمة معلومة عامة، ومفيش أي مفتاح بيتكتب أو بيظهر هنا.",
  "These two fields decide where deployments go.": "الخانتين دول بيحددوا النشر هيروح فين.",
  "A wrong address sends a client's platform to the wrong machine. A wrong fingerprint makes the panel trust a machine that is not this server. Check both on the server itself, for example in the provider's console. The fingerprint is public, not a secret.":
    "عنوان غلط يعني منصة العميل تروح على جهاز تاني. بصمة غلط يعني اللوحة تثق في جهاز مش هو السيرفر ده. راجع الاتنين من السيرفر نفسه، مثلاً من شاشة شركة الاستضافة. البصمة معلومة عامة، مش سر.",
  "SSH host-key fingerprint (public)": "بصمة السيرفر (عامة)", "As the server reports it. It starts with SHA256.": "زي ما السيرفر بيقولها. بتبدأ بـ SHA256.",
  "It asks for a fresh code from your authenticator app, tells every Owner, and is recorded in the audit log.": "هيطلب كود جديد من تطبيق المصادقة، وهيبلّغ كل المُلّاك، وهيتسجل في سجل المراجعة.",
  "Confirm and start the hold": "أكّد وابدأ ساعة الانتظار", "Save the address and key": "احفظ العنوان والبصمة",
  "Saving starts a 1-hour hold.": "الحفظ بيبدأ ساعة انتظار.", "For one hour no deployment reaches this server, and any Owner can revert to the values from before the hold.": "لمدة ساعة مفيش نشر هيوصل السيرفر ده، وأي مالك يقدر يرجّع القيم القديمة.",
  "A hold is already running: this change starts a new hour, and a revert still restores the values from before the first change.": "فيه ساعة انتظار شغّالة: التغيير ده بيبدأ ساعة جديدة، والرجوع لسه بيرجّع القيم اللي قبل أول تغيير.",
  "After the hour the new values are in force.": "بعد الساعة القيم الجديدة بتشتغل.",
  "It takes effect at once: this server is new.": "هيشتغل فوراً: السيرفر ده جديد.", "There is nothing to revert on a new server. If something is wrong, set the values again.": "السيرفر الجديد مفيش عليه حاجة ترجع. لو فيه غلطة، حدّد القيم تاني.",
  "Saved. The 1-hour hold has started.": "اتحفظ. ساعة الانتظار بدأت.", "Saved. It takes effect now.": "اتحفظ، وشغّال من دلوقتي.",
  "Address or host key change on hold": "تغيير العنوان أو البصمة مستني", "No deployment reaches this server until {time}.": "مفيش نشر هيوصل السيرفر ده لحد {time}.",
  "As an Owner you can revert to the values from before the hold.": "إنت مالك، فتقدر ترجّع القيم القديمة.", "An Owner can revert to the values from before the hold until then.": "أي مالك يقدر يرجّع القيم القديمة لحد الوقت ده.",
  "New (on hold)": "الجديد (مستني)", "Before the hold (a revert restores)": "القديم (اللي هيرجع)",
  "Revert": "رجّع القديم", "Revert now": "رجّع دلوقتي", "Revert the address and host key of {name}?": "ترجّع عنوان وبصمة {name}؟", "Reverted. The hold has ended.": "اترجّع، والانتظار خلص.",
  "The address and fingerprint go back at once to the values from before the hold, and the hold ends. Every Owner is told, and the revert is recorded in the audit log.": "العنوان والبصمة هيرجعوا فوراً للقيم القديمة، والانتظار هيخلص. كل المُلّاك هيتبلّغوا، والرجوع هيتسجل في سجل المراجعة.",
  "You will be asked for a fresh code from your authenticator app.": "هيتطلب منك كود جديد من تطبيق المصادقة.",
  "Only an Owner can revert a change of a server's address or host key.": "المالك بس يقدر يرجّع تغيير عنوان السيرفر أو بصمته.", "No change of this server's address or host key is on hold any more.": "مبقاش فيه تغيير مستني على السيرفر ده.",
  // ServerForm.tsx
  "Read only in this form. Change them with “Set address and host key” on the server's page: it asks for a fresh authenticator code, and a server already in use then waits one hour.": "للقراءة بس هنا. غيّرهم من «حدّد العنوان والبصمة» في صفحة السيرفر: هيطلب كود جديد من تطبيق المصادقة، ولو السيرفر شغّال قبل كده هيستنى ساعة.",
  "Not set here. Once the server is created, set them with “Set address and host key” on its page: it asks for a fresh authenticator code.": "مش بيتحددوا هنا. بعد ما السيرفر يتعمل، حدّدهم من «حدّد العنوان والبصمة» في صفحته: هيطلب كود جديد من تطبيق المصادقة.",
};
