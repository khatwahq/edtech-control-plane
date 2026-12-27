/** Arabic of the leads (features/crm/leads and the lead's form), from boards 70 to 74. The key is the English on the screen. */
export const CRM_AR: Record<string, string> = {
  // the list
  "Leads pages": "صفحات العملاء المحتملين", "All leads": "كل العملاء", "Today · control": "النهارده", "Lead views": "عروض العملاء",
  "Mine": "بتوعي", "Follow up today": "متابعة النهارده", "Never contacted": "متكلّمش لسه", "Export Excel": "تصدير Excel",
  "Search leads": "دوّر في العملاء", "Name, brand, phone, email": "الاسم، البراند، الموبايل، الإيميل", "Stage: all": "المرحلة: الكل", "Owner: all": "المسؤول: الكل",
  "Show as a board": "اعرضهم كلوحة مراحل", "Leads table, scrolls sideways": "جدول العملاء، بيتسحب يمين وشمال",
  "Lead": "العميل", "Next follow-up": "المتابعة الجاية", "Last action": "آخر إجراء", "What was said": "اتقال إيه", "Priority": "الأولوية",
  "Owner · section": "المسؤول", "Source": "المصدر", "Subject": "الموضوع", "Came in": "دخل يوم",
  "High": "عالية", "Med": "متوسطة", "Low": "قليلة", "Unassigned": "من غير مسؤول", "Me": "أنا",
  "Show · control": "اظهر", "Logged": "اتسجّل", "Show the phone of {name}": "اظهر موبايل {name}", "Show the WhatsApp number of {name}": "اظهر رقم واتساب {name}", "Show the WhatsApp number": "اظهر رقم الواتساب",
  "Any time": "في أي وقت", "Today · section": "النهارده", "today · section": "النهارده", "Came in {when}": "دخل {when}",
  "Show more": "اعرض أكتر", "Show more about {name}": "اعرض أكتر عن {name}", "Log action": "سجّل إجراء", "Log an action on {name}": "سجّل إجراء على {name}",
  "Select {name}": "حدّد {name}", "Select every lead on this page": "حدّد كل العملاء في الصفحة", "Selected leads": "العملاء المحددين",
  "{first} to {last} of {count}": "{first} لحد {last} من {count}", "Drag the table sideways": "اسحب الجدول يمين وشمال", "move · rule": "تنقّل", "log action · rule": "سجّل إجراء",
  "selected · control": "اتحدد",
  "Looking for this number or email…": "بندوّر على الرقم أو الإيميل ده…", "Only a lead with exactly this phone number or email is shown.": "بيظهر بس العميل اللي عنده نفس الرقم أو الإيميل ده بالظبط.", "Clear the search": "امسح البحث",
  "We could not load the leads": "معرفناش نحمّل العملاء المحتملين", "No leads yet": "مفيش عملاء محتملين لسه", "Add the first lead: a teacher you are talking to.": "ضيف أول عميل: مدرس بتتكلم معاه.", "The leads assigned to you show here.": "العملاء المتوزعين عليك هيظهروا هنا.",
  "No lead matches": "مفيش عميل بالمواصفات دي", "Try another view, or clear the search and the filters.": "جرّب عرض تاني، أو امسح البحث والفلاتر.",
  // the filter menu
  "Filter leads": "فلتر العملاء", "Any": "أي حاجة", "Due now": "وقتها دلوقتي", "Upcoming": "جاية", "No next step": "من غير خطوة جاية",
  "Lost and converted": "اللي خسرناهم واللي اتكسبوا", "Not included": "مش ظاهرين", "Included": "ظاهرين", "Lost reason": "سبب الخسارة", "Show the leads": "اعرض العملاء",
  // in bulk
  "Assign": "وزّع على مسؤول", "Assign the chosen leads ({n})": "وزّع العملاء المحددين ({n})", "Their open follow-ups move with them. If one lead cannot be assigned, none is.": "المتابعات المفتوحة هتتنقل معاهم. لو عميل واحد مينفعش يتوزّع، مش هيتوزّع حد.",
  "Choose a person": "اختار حد", "Loading…": "بنحمّل…", "Assigned: {n}": "اتوزّع: {n}",
  "Change stage": "غيّر المرحلة", "Change the stage of the chosen leads ({n})": "غيّر مرحلة العملاء المحددين ({n})", "Winning or losing a lead is done on its own page. If one lead cannot move, none does.": "لو العميل اتكسب أو خسرناه، سجّلها من صفحته. لو عميل واحد مينفعش يتنقل، مش هيتنقل حد.",
  "Choose a stage": "اختار مرحلة", "Moved: {n}": "اتنقل: {n}", "A converted lead is chosen: its stage is final.": "فيه عميل محدد بقى عميل فعلي: مرحلته نهائية.",
  // the pipeline's own stages, sources and lost reasons; a renamed one shows as it was written
  "New": "جديد", "Contacted": "اتكلّمنا", "Qualified": "مناسب لينا", "Demo booked": "ديمو متحجز", "Demo done": "الديمو تم", "Offer sent": "العرض اتبعت", "Negotiating": "بنتفاوض", "Converted": "بقى عميل", "Lost": "خسرناه",
  "Referral": "ترشيح", "Facebook": "فيسبوك", "Instagram": "إنستجرام", "Website": "الموقع", "Event": "فعالية", "Outreach": "تواصل مننا",
  "Not interested": "مش مهتم", "Price": "السعر", "Chose another provider": "اختار حد تاني", "No response": "مردّش علينا", "Not a fit": "مش مناسب لينا", "Timing": "التوقيت",
  // what was done, and its result
  "Meeting": "مقابلة", "Demo": "ديمو", "Answered": "ردّ", "No answer": "مردّش", "Busy": "مشغول", "Wrong number": "رقم غلط", "Replied": "ردّ على الرسالة", "No reply": "مردّش على الرسالة", "Sent": "اتبعت",
  "Held · control": "تمّت", "No show": "محضرش", "Rescheduled": "اتأجّلت", "Cancelled": "اتلغت", "Call back later": "نكلّمه بعدين", "Interested": "مهتم",
  // the lead's form
  "Add lead": "ضيف عميل محتمل", "Edit {name}": "عدّل {name}", "Saved on the version you opened; if someone else changed it meanwhile you will see their change first.": "لو حد تاني عدّل العميل في الوقت ده، هتشوف تعديله الأول.", "A new lead starts at the first stage of the pipeline.": "العميل الجديد بيبدأ من أول مرحلة.",
  "How the teacher is known to students; it becomes the client's name on conversion.": "الاسم اللي الطلبة عارفين المدرس بيه. ده هيبقى اسم العميل لما يتعاقد.", "The subject or field taught, for example “Physics, secondary stage”.": "المادة أو المجال، زي «فيزياء ثانوي».",
  "No source": "من غير مصدر", "Leave empty to keep the current one ({current}).": "سيبها فاضية عشان تفضل زي ما هي ({current}).", "Not set.": "مش متسجّل.", "Egypt (+20) is assumed when no country code is typed.": "لو ما كتبتش كود الدولة، هنعتبره مصر (\u2066+20\u2069).",
  "A short standing summary. Dated notes go in the Notes tab.": "ملخص قصير ثابت. الملاحظات اللي بتاريخ مكانها تبويب الملاحظات.", "Lead added.": "العميل اتضاف.", "Lead updated.": "العميل اتعدّل.",
  // refusals
  "You don't have the CRM permission for this lead.": "مالكش صلاحية على العميل ده.", "You can't give someone access to this lead that you don't have yourself.": "مينفعش تدّي حد صلاحية على العميل ده وإنت مش معاك.",
  "This person can't be given this lead: they can't see it (they need the permission to view leads).": "الشخص ده مينفعش ياخد العميل: محتاج صلاحية يشوف العملاء المحتملين الأول.",
  "A lead with this phone number or email address already exists. Ask someone who can see every lead to find it.": "فيه عميل محتمل بنفس الرقم أو الإيميل فعلًا. اسأل حد بيشوف كل العملاء يلاقيه.",
  "This lead is converted: its stage is final.": "العميل ده بقى عميل فعلي: مرحلته نهائية.", "This lead is lost. Reopen it first.": "العميل ده متسجّل إننا خسرناه. افتحه تاني الأول.",
  "This lead's personal data was erased, so it can't be converted.": "بيانات العميل ده اتمسحت، فمينفعش يتحوّل لعميل.", "Only a lost lead can be reopened.": "بس العميل اللي خسرناه هو اللي ينفع يتفتح تاني.",
  "The pipeline has no active open stage. Ask an Owner to set the pipeline up.": "مفيش مرحلة مفتوحة شغّالة. اطلب من المالك يظبط المراحل.", "This follow-up is already done or cancelled.": "المتابعة دي خلصت أو اتلغت فعلًا.",
  "This lead has no such contact any more. Reload the page.": "البيان ده مبقاش موجود عند العميل. حمّل الصفحة تاني.", "This lead no longer exists, or it is no longer assigned to you. Reload the page.": "العميل ده مبقاش موجود، أو مبقاش متوزّع عليك. حمّل الصفحة تاني.",
  "Someone else changed this lead meanwhile, so nothing was saved. Reload to see their change, then try again.": "حد تاني عدّل العميل في الوقت ده، فمفيش حاجة اتحفظت. حمّل الصفحة تاني وجرّب.",
  "This page is out of date. Reload it and try again.": "الصفحة دي قديمة. حمّلها تاني وجرّب.",
  "Too many contact requests. Try again later.": "طلبات كتير على بيانات التواصل. جرّب تاني بعد شوية.",
  "Too many contact requests for now. Showing a contact, looking up a number or an email, and the duplicate check all count. Wait a while and try again.": "طلبت أرقام كتير في وقت قصير. إظهار الأرقام والبحث برقم أو إيميل والتأكد من التكرار كلهم بيتحسبوا. استنى شوية وجرّب.",
};
