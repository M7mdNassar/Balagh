"""Translate fixed UI text only. Each async update or delivery owns its locale."""

from contextvars import ContextVar

language = ContextVar("language", default="ar")
EN = {
    "أهلاً بك في بلاغ. اختر بدء بلاغ جديد.": "Welcome to Balagh. How can we help?",
    "بلاغ جديد": "Submit a report",
    "تابع بلاغاتك": "Track my reports",
    "اسأل البلدية": "Ask the Municipality",
    "اختر تصنيف البلاغ.": "Choose a category.",
    "لا توجد تصنيفات متاحة الآن.": "No categories are currently available.",
    "اكتب وصف المشكلة بالعربية.": "Describe the issue in writing.",
    "أرسل وصفاً نصياً أو تسجيلاً صوتياً بالعربية.": "Type a description or send an Arabic voice note.",
    "إعادة المحاولة": "Try again",
    "النص المفرّغ:\n": "Transcript:\n",
    "\nأكّد النص أو أرسل نسخة معدّلة منه.": "\nConfirm this text or send a corrected version.",
    "تأكيد النص": "Confirm text",
    "ما المشكلة التي لاحظتها؟ أضف تفصيلاً قصيراً يساعد على فهم البلاغ.": (
        "What did you notice? Add one short detail."
    ),
    "المتابعة بالنص الحالي": "Keep this description",
    "أرسل حتى ثلاث صور (": "Add up to three photos (",
    "/3)، أو انتقل إلى الموقع.": "/3) or continue to location.",
    "متابعة بالصور المرفقة": "Continue with photos",
    "متابعة بدون صور": "Skip photos",
    "أنا في مكان المشكلة": "I am at the location",
    "اكتب اسم الحي أو معلم قريب، مثل قرب المدرسة، أو أرسل موقعاً على الخريطة.": (
        "Enter the neighbourhood or nearby landmark, or send a map pin."
    ),
    "أرسل نقطة موقع المشكلة من قائمة المرفقات، أو اكتب اسم الحي ومعلماً قريباً.": (
        "Share the issue location using the attachment menu or type the "
        "neighbourhood and a nearby landmark."
    ),
    "غير واضح": "Unclear",
    "راجع البلاغ\nالتصنيف: ": "Review your report\nCategory: ",
    "\nالوصف: ": "\nDescription: ",
    "\nالصور: ": "\nPhotos: ",
    "\nالموقع: ": "\nLocation: ",
    "\nتُرسل البيانات إلى البلدية لمعالجة البلاغ. هل تؤكد الإرسال؟": (
        "\nThese details will be sent to the municipality. Submit now?"
    ),
    "تأكيد الإرسال": "Confirm submission",
    "تعديل الوصف": "Edit description",
    "تعديل الموقع": "Edit location",
    "استخدم /start لاستئناف البلاغ.": "Use /start to resume your report.",
    "١/٥ · التصنيف": "1/5 · Category",
    "٢/٥ · الوصف": "2/5 · Description",
    "٢/٥ · مراجعة التفريغ": "2/5 · Review transcript",
    "٢/٥ · تفاصيل البلاغ": "2/5 · Report details",
    "٣/٥ · الصور": "3/5 · Photos",
    "٤/٥ · الموقع": "4/5 · Location",
    "٥/٥ · التأكيد": "5/5 · Confirm",
    "رجوع": "Back",
    "إلغاء البلاغ": "Cancel report",
    "تغيرت المسودة. تابع من الخطوة الحالية.": "The draft changed. Continue from the current step.",
    "تعذّر تفريغ التسجيل. أعد المحاولة أو أرسل نصاً.": (
        "Transcription failed. Retry or type your description."
    ),
    "تعذّر حفظ الصورة. أرسل صورة صالحة بحجم لا يتجاوز ٥ ميغابايت.": (
        "Could not save the photo. Send a valid image up to 5 MiB."
    ),
    "افتح سجل بلاغاتك. يعمل الرابط مرة واحدة وتنتهي صلاحيته خلال دقائق.": (
        "Open your report history. The link works once and expires in a few minutes."
    ),
    "عرض بلاغاتي": "View my reports",
    "تابع الرد على طلب المعلومات أو أرسل /start.": "Continue your reply or send /start.",
    "انتهت مهلة السؤال. لم تُحفظ الرسالة.": "Question entry expired. Your message was not saved.",
    (
        "اسأل البلدية\nاكتب سؤالك هنا (٣–٤٠٠ حرفاً). مثال: كيف أبلغ عن "
        "تسرب المياه؟\nتجنّب كتابة بياناتك الشخصية."
    ): (
        "Ask the Municipality\nType your question here (3–400 "
        "characters). For example, how do I report a water leak?\nAvoid personal information."
    ),
    "استلمنا استفسارك. سنرسل الإجابة هنا عند توفر الخدمة.": (
        "Question received. We will reply here when the service is available."
    ),
    "لديك استفسار قيد المعالجة. ستصلك الإجابة هنا.": (
        "You have a question in progress. Your answer will arrive here."
    ),
    "سؤال آخر": "Another question",
    "متابعة البلاغ": "Resume report",
    "القائمة الرئيسية": "Main menu",
    "هل تريد إلغاء هذا البلاغ؟": "Cancel this report?",
    "نعم، ألغِ البلاغ": "Yes, cancel report",
    ("شارك موقعك الحالي إذا كنت في مكان المشكلة. يمكنك أيضاً كتابة اسم الحي والمعلم القريب."): (
        "Share your current location only if you are at the issue. You "
        "can also type the neighbourhood and nearest landmark."
    ),
    "مشاركة موقعي الحالي": "Share current location",
    "لم تُضف الصورة. الحد ثلاث صور.": "Photo not added. Three photos maximum.",
    "تم حفظ البلاغ. الرقم المرجعي: ": "Report saved. Reference:\n",
    "\nالبلاغ بانتظار البلدية. احتفظ بالرقم للمتابعة.": (
        "\nAwaiting municipal review. Keep this reference for tracking."
    ),
    "\nاحتفظ بالرقم. قد تطلب البلدية معلومات إضافية عن الموقع.": (
        "\nKeep your reference. The municipality may ask for more location details."
    ),
    "\nقد يتأخر التحليل الآلي للصور دون أن يؤثر ذلك على حفظ البلاغ.": (
        "\nPhoto analysis can take longer. Your report is saved."
    ),
    "\nاستخدم /track لمتابعة البلاغ.": "\nUse /track to follow your report.",
    "\nلتحديد الموقع، أرسل:\n/info ": "\nTo provide your location, send:\n/info ",
    "التصنيف لم يعد متاحاً.": "This category is no longer available.",
    "أكمل مسودة البلاغ الحالية أو ألغها قبل إرسال معلومات إضافية.": (
        "Complete or cancel your current draft before providing more information."
    ),
    "تم إلغاء الرد. يمكنك العودة من خلال أمر البلاغ.": (
        "Reply cancelled. Use the report command to return."
    ),
    "استخدم أمر /info متبوعاً بالرقم المرجعي الوارد في الإشعار.": (
        "Send /info followed by the reference in your notification."
    ),
    "لا يوجد طلب معلومات نشط لهذا البلاغ.": "No active request for information on this report.",
    "أرسل نقطة الموقع أو اسم الحي ومعلماً قريباً.": (
        "Send a map pin or a neighbourhood with a nearby landmark."
    ),
    "أرسل المعلومات المطلوبة في رسالة نصية قصيرة أو أرسل نقطة الموقع.": (
        "Send a short reply or a map pin."
    ),
    "أرسل المواطن نقطة موقع.": "The citizen shared a location.",
    "الموقع غير واضح. أرسل نقطة الموقع أو اسم الحي ومعلماً قريباً.": (
        "Unclear location. Send a pin or a neighbourhood and landmark."
    ),
    "حُفظت المعلومات الإضافية وعاد البلاغ إلى قائمة المراجعة.": (
        "Details saved. Your report is back in the review queue."
    ),
    "هذا الزر لا يخص المسودة الحالية.": "This button belongs to an earlier draft step.",
    "التصنيف غير متاح.": "Category unavailable.",
    "الوصف طويل جداً. أرسل وصفاً أقصر.": "Description too long. Please shorten it.",
    "التسجيل الصوتي غير متاح حالياً. اكتب وصف المشكلة.": "Voice is unavailable. Type a description.",
    "أرسل تسجيلاً صوتياً لا يتجاوز دقيقة واحدة و٥ ميغابايت، أو أرسل نصاً.": (
        "Send a voice note up to one minute and 5 MiB or type a description."
    ),
    "لم تُضف الصورة. الحد ٥ ميغابايت لكل صورة.": (
        "Photo not added. Each image must be at most 5 MiB."
    ),
    "وصلت المعلومات الإضافية وعاد البلاغ إلى قائمة المراجعة.": (
        "Details received. Your report is back in review."
    ),
    "البلاغ قيد المراجعة.": "Your report is under review.",
    "تم قبول البلاغ.": "Your report was accepted.",
    "العمل على البلاغ قيد التنفيذ.": "Work has started.",
    "تمت معالجة البلاغ وهو بانتظار التحقق.": "Work is complete and awaiting verification.",
    "تم إغلاق البلاغ.": "Your report is closed.",
    "تم إغلاق البلاغ لعدم ورود المعلومات المطلوبة.": (
        "Your report was closed because no response was received."
    ),
    "تعذّر قبول البلاغ.": "Your report was declined.",
    "نحتاج معلومات إضافية لمعالجة البلاغ.": "We need more information about your report.",
    "\nالرقم المرجعي: ": "\nReference: ",
    "\nللرد، أرسل هذا الأمر ثم أرسل المعلومات:\n/info ": (
        "\nSend this command and then the requested details:\n/info "
    ),
    "متابعة بلاغك لدى البلدية · الرقم المرجعي: ": "Municipal follow-up · Reference: ",
    "انتهت صلاحية مسودة البلاغ. يمكنك بدء بلاغ جديد.": (
        "Your draft expired. You can start a new report."
    ),
}


def tr(message: str) -> str:
    return EN[message] if language.get() == "en" else message


def choose(ar: str, en: str) -> str:
    return en if language.get() == "en" else ar


def category(slug: str, name: str) -> str:
    return {
        "roads": choose("الطرق", "Roads"),
        "water": choose("المياه", "Water"),
        "waste": choose("النفايات", "Waste"),
        "street-lighting": choose("إنارة الشوارع", "Street lighting"),
    }.get(slug, name)
