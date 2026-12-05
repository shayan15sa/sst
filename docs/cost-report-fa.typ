#set page(
  paper: "a4",
  margin: (top: 15mm, bottom: 15mm, left: 16mm, right: 16mm),
  header: context {
    if counter(page).get().first() > 1 [
      #set text(size: 8.5pt, fill: rgb("#64748b"))
      گزارش هزینه و ظرفیت مصرف API — سامانه زیرنویس زنده وبینار
      #h(1fr)
      صفحه #counter(page).display()
      #v(3pt)
      #line(length: 100%, stroke: 0.5pt + rgb("#e2e8f0"))
    ]
  },
  footer: [
    #line(length: 100%, stroke: 0.5pt + rgb("#e2e8f0"))
    #v(3pt)
    #set text(size: 8pt, fill: rgb("#64748b"))
    ساخته‌شده برای پروژه زیرنویس زنده Deepgram + OpenRouter + OBS
    #h(1fr)
    #text(dir: std.ltr)[2026-12-05]
  ],
)

#set text(
  font: ("Vazirmatn", "Noto Sans Arabic", "Noto Sans"),
  lang: "fa",
  region: "IR",
  dir: rtl,
  size: 9.6pt,
  fill: rgb("#1e293b"),
)

#set par(leading: 0.65em, justify: false)

#let en(body) = text(dir: std.ltr, font: ("Noto Sans", "Vazirmatn"), body)
#let mono(body) = box(
  fill: rgb("#f1f5f9"),
  radius: 2.5pt,
  inset: (x: 3.5pt, y: 1pt),
  baseline: 1pt,
)[#text(dir: std.ltr, font: ("DejaVu Sans Mono", "Noto Sans"), size: 7.7pt, fill: rgb("#0f172a"), body)]

#let kpi(title, value, sub, accent) = box(
  width: 1fr,
  fill: rgb("#f8fafc"),
  stroke: (top: 3pt + accent, rest: 0.75pt + rgb("#e2e8f0")),
  radius: 6pt,
  inset: 9.5pt,
)[
  #text(size: 8.3pt, fill: rgb("#64748b"), weight: "bold")[#title]
  #v(4pt)
  #text(size: 14.5pt, fill: rgb("#0f172a"), weight: "bold")[#en(value)]
  #v(3pt)
  #text(size: 8pt, fill: rgb("#475569"))[#sub]
]

#let callout(title, body, bg, border) = block(
  width: 100%,
  fill: bg,
  stroke: (right: 3.5pt + border, rest: 0.6pt + border.lighten(55%)),
  radius: 5pt,
  inset: 9.5pt,
  breakable: false,
)[
  #text(weight: "bold", size: 9.5pt, fill: border.darken(25%))[#title]
  #v(3pt)
  #text(size: 9pt, fill: rgb("#1e293b"))[#body]
]

#let section_title(num, title) = block(sticky: true, below: 5pt)[
  #v(7pt)
  #text(size: 11.8pt, weight: "bold", fill: rgb("#0f172a"))[
    #text(fill: rgb("#2563eb"))[#num.] #title
  ]
  #v(2pt)
  #line(length: 100%, stroke: 0.8pt + rgb("#cbd5e1"))
]

// Title Banner
#block(
  width: 100%,
  fill: rgb("#0f172a"),
  radius: 8pt,
  inset: 14pt,
)[
  #text(size: 15pt, weight: "bold", fill: rgb("#ffffff"))[
    گزارش هزینه، نرخ مصرف ساعتی و ظرفیت باقی‌مانده API
  ]
  #v(4pt)
  #text(size: 9.2pt, fill: rgb("#cbd5e1"))[
    تحلیل هزینه ۱ ساعته و ۱۰ ساعته برای زیرنویس زنده انگلیسی (#en[Deepgram Nova-3]) و ترجمه هم‌زمان فارسی (#en[OpenRouter Gemini Flash-Lite])
  ]
]

#v(8pt)

// KPI Cards
#grid(
  columns: (1fr, 1fr, 1fr),
  gutter: 8pt,
  kpi(
    "اعتبار باقی‌مانده Deepgram",
    "$199.95",
    [از مجموع #en[\$200.00] اولیه (#en[\$0.05] مصرف‌شده)],
    rgb("#2563eb"),
  ),
  kpi(
    "اعتبار باقی‌مانده OpenRouter",
    "$0.9986",
    [از مجموع #en[\$1.00] اولیه (#en[\$0.0014] مصرف‌شده)],
    rgb("#10b981"),
  ),
  kpi(
    "گلوگاه ظرفیت فعلی",
    "~27 - 34 hrs",
    [با مدل پیش‌فرض #mono("gemini-2.5-flash-lite")],
    rgb("#f59e0b"),
  ),
)

#section_title("۱", "هزینه تبدیل گفتار به متن (Deepgram Nova-3 Streaming)")

سرویس #en[Deepgram] هزینه را بر اساس *مدت زمان باز بودن جریان صوتی* (چه هنگام صحبت و چه در سکوت حین وبینار) محاسبه می‌کند. نرخ‌های رسمی لایه #en[Pay-As-You-Go] برای مدل تک‌زبانه انگلیسی (#en[Nova-3 Monolingual Streaming]) به شرح زیر است:

#v(4pt)
#table(
  columns: (2.4fr, 1fr, 1fr, 1fr, 1.3fr),
  align: (right, center, center, center, center),
  inset: 6.5pt,
  stroke: 0.6pt + rgb("#cbd5e1"),
  fill: (_, row) => if row == 0 { rgb("#1e293b") } else if calc.odd(row) { rgb("#ffffff") } else { rgb("#f8fafc") },
  table.header(
    text(fill: white, weight: "bold")[پیکربندی],
    text(fill: white, weight: "bold")[نرخ دقیقه‌ای],
    text(fill: white, weight: "bold")[هزینه ۱ ساعت],
    text(fill: white, weight: "bold")[هزینه ۱۰ ساعت],
    text(fill: white, weight: "bold")[ظرفیت با #en[\$199.95]],
  ),
  [بدون فایل واژه‌نامه (#mono("--keyterms-file"))],
  en[\$0.0077],
  [*#en[\$0.462]*],
  [*#en[\$4.62]*],
  [*۴۳۲.۸ ساعت*],
  [با واژه‌نامه تخصصی #en[(Keyterm Prompting)]],
  en[\$0.0090],
  [*#en[\$0.540]*],
  [*#en[\$5.40]*],
  [*۳۷۰.۳ ساعت*],
)

#v(3pt)
#text(size: 8.5pt, fill: rgb("#475569"))[
  توضیح: افزودنی #en[Keyterm Prompting] مبلغ #en[\$0.0013] در دقیقه به نرخ پایه اضافه می‌کند، اما دقت نام‌های خاص، اصطلاحات فنی و اختصارهای وبینار را به‌شکل محسوسی بالا می‌برد.
]

#section_title("۲", "هزینه ترجمه فارسی در OpenRouter (مقایسه مدل‌های Flash-Lite)")

در پیاده‌سازی فعلی (#mono("translator.py"))، تنها جملات نهایی‌شده ترجمه می‌شوند (نه متن‌های موقت #en[interim]). بر اساس ساختار پرامپت پروژه و بافر جمله‌بندی، فرض‌های مصرف در یک وبینار واقعی چنین است:

- *اندازه هر درخواست:* حدود *۳۵۰ توکن ورودی* (پرامپت سیستم + حداکثر ۴ نوبت قبلی برای حفظ انسجام + جمله جدید) و حدود *۳۵ توکن خروجی* (ترجمه فارسی).
- *تعداد درخواست در ساعت (مکالمه پیوسته و فعال):* *۷۵۰ درخواست در ساعت* معادل #en[0.2625M] توکن ورودی و #en[0.02625M] توکن خروجی. *(در وبینارهای معمولی با مکث و پرسش‌وپاسخ، حدود ۶۰۰ درخواست در ساعت یعنی ~۲۰٪ کمتر است.)*

#v(4pt)
#table(
  columns: (2.3fr, 1.3fr, 1.15fr, 1.1fr, 1.35fr),
  align: (right, center, center, center, center),
  inset: 6.5pt,
  stroke: 0.6pt + rgb("#cbd5e1"),
  fill: (_, row) => if row == 0 { rgb("#1e293b") } else if row == 2 { rgb("#eff6ff") } else if calc.odd(row) { rgb("#ffffff") } else { rgb("#f8fafc") },
  table.header(
    text(fill: white, weight: "bold")[مدل در OpenRouter],
    text(fill: white, weight: "bold")[تعرفه (ورودی / خروجی به ازای 1M)],
    text(fill: white, weight: "bold")[۱ ساعت (۷۵۰ فراخوانی)],
    text(fill: white, weight: "bold")[۱۰ ساعت (۷٬۵۰۰ فراخوانی)],
    text(fill: white, weight: "bold")[ظرفیت با #en[\$0.9986]],
  ),
  [#mono("google/gemini-2.0-flash-lite-001")],
  en[\$0.075 / \$0.30],
  [*#en[\$0.028]* #linebreak() #text(size: 7.6pt, fill: rgb("#64748b"))[(۶۰۰ تماس: #en[\$0.022])]],
  [*#en[\$0.28]*],
  [*۳۶ تا ۴۵ ساعت*],
  [#mono("google/gemini-2.5-flash-lite") #linebreak() #text(size: 7.8pt, fill: rgb("#1d4ed8"), weight: "bold")[پیش‌فرض فعلی برنامه]],
  en[\$0.10 / \$0.40],
  [*#en[\$0.037]* #linebreak() #text(size: 7.6pt, fill: rgb("#64748b"))[(۶۰۰ تماس: #en[\$0.029])]],
  [*#en[\$0.37]*],
  [*۲۷ تا ۳۴ ساعت*],
  [#mono("google/gemini-3.1-flash-lite-preview") #linebreak() #text(size: 7.8pt, fill: rgb("#b45309"))[تخمین مدل جدیدتر]],
  en[\$0.25 / \$1.50],
  [*#en[\$0.105]* #linebreak() #text(size: 7.6pt, fill: rgb("#64748b"))[(۶۰۰ تماس: #en[\$0.084])]],
  [*#en[\$1.05]*],
  [*۹.۵ تا ۱۲ ساعت*],
)

#v(5pt)
#callout(
  "نکته مهم درباره google/gemini-3.1-flash-lite-preview",
  [
    مدل #mono("gemini-3.1-flash-lite-preview") حدود ۲.۸ برابر گران‌تر از نسخه #en[2.5-flash-lite] است و نرخ خروجی آن #en[\$1.50] به ازای هر ۱ میلیون توکن محاسبه می‌شود (شامل توکن‌های تفکر / #en[reasoning] در صورت فعال‌بودن). با اعتبار فعلی #en[\$0.9986] در OpenRouter، یک وبینار ۱۰ ساعته بسیار نزدیک به اتمام سقف ۱ دلاری خواهد بود؛ در حالی که با #mono("gemini-2.5-flash-lite") حدود ۲۷ تا ۳۴ ساعت و با #mono("gemini-2.0-flash-lite-001") حدود ۳۶ تا ۴۵ ساعت ظرفیت دارید.
  ],
  rgb("#fffbeb"),
  rgb("#d97706"),
)

#section_title("۳", "جمع کل هزینه عملیاتی (Deepgram + OpenRouter با هم)")

جدول زیر مجموع هزینه واقعی سامانه (تبدیل گفتار انگلیسی + ترجمه هم‌زمان فارسی در حالت فعال ۷۵۰ فراخوانی در ساعت) را نمایش می‌دهد:

#v(4pt)
#table(
  columns: (2.5fr, 1.15fr, 1.15fr, 1.15fr, 1.15fr),
  align: (right, center, center, center, center),
  inset: 6.5pt,
  stroke: 0.6pt + rgb("#cbd5e1"),
  fill: (_, row) => if row == 0 { rgb("#0f172a") } else if row == 2 { rgb("#ecfdf5") } else if calc.odd(row) { rgb("#ffffff") } else { rgb("#f8fafc") },
  table.header(
    text(fill: white, weight: "bold")[ترکیب مدل‌ها],
    text(fill: white, weight: "bold")[۱ ساعت (بدون واژه‌نامه)],
    text(fill: white, weight: "bold")[۱ ساعت (با واژه‌نامه)],
    text(fill: white, weight: "bold")[۱۰ ساعت (بدون واژه‌نامه)],
    text(fill: white, weight: "bold")[۱۰ ساعت (با واژه‌نامه)],
  ),
  [#en[Deepgram + #mono("gemini-2.0-flash-lite-001")]],
  en[\$0.490],
  en[\$0.568],
  en[\$4.90],
  en[\$5.68],
  [*#en[Deepgram + #mono("gemini-2.5-flash-lite")]*],
  [*#en[\$0.499]*],
  [*#en[\$0.577]*],
  [*#en[\$4.99]*],
  [*#en[\$5.77]*],
  [#en[Deepgram + #mono("gemini-3.1-flash-lite-preview")]],
  en[\$0.567],
  en[\$0.645],
  en[\$5.67],
  en[\$6.45],
)

#section_title("۴", "جمع‌بندی و پیشنهاد کاربردی")

#callout(
  "پیشنهاد برای اجرای وبینار با بودجه فعلی",
  [
    - *اعتبار Deepgram (#en[\$199.95]):* برای بیش از ۳۷۰ ساعت پخش زنده با واژه‌نامه کافی است؛ پس با خیال راحت فایل #mono("--keyterms-file") را برای دقت بالاتر نام‌ها و اصطلاحات فعال نگه دارید.
    - *مدل ترجمه پیشنهادی:* استفاده از #mono("google/gemini-2.5-flash-lite") بهترین تعادل بین کیفیت فارسی روان و مصرف اعتبار ۱ دلاری (~۲۷ تا ۳۴ ساعت) را می‌دهد.
    - *تغییر مدل در آینده:* هر زمان بخواهید می‌توانید در رابط گرافیکی (بخش #en[Model]) یا از خط فرمان با گزینه #mono("--translate-model google/gemini-3.1-flash-lite-preview") مدل را عوض کنید.
  ],
  rgb("#eff6ff"),
  rgb("#2563eb"),
)
