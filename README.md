# AutoData Studio — Flask Edition

نسخة **Flask** كاملة ومستقلة من منصة **AutoData Studio** لتحليل وتنظيف وتصوير البيانات تلقائياً بدون أي Hardcoding، مع محركات التحليل (`modules/`).

## الأقسام الـ 7 المتوفرة
1. **Dashboard**: مؤشرات الأداء KPI + تقييم جودة البيانات (0–100) + تقرير الجودة التلقائي.
2. **Data Explorer**: رفع ملفات CSV (مع كشف الترميز والفاصل تلقائياً) و Excel (مع اختيار الشيت)، نظرة عامة على الأعمدة، Head/Tail، الإحصاءات الوصفية، وفلترة تفاعلية متعددة الأعمدة مع تصدير النتائج.
3. **Data Cleaning**: توحيد علامات القيم المفقودة، تنظيف النصوص وحالة الأحرف (Canonical Mode)، تحويل أنواع البيانات مع معاينة القيم المتأثرة، حذف التكرارات (كاملة / حسب ID مع إزالة `_DUP` / Subset)، معالجة القيم المفقودة، كشف ومعالجة القيم الشاذة بـ IQR + فلتر Min/Max، مع **Undo** و **Reset** وسجل التدقيق **Audit Log**.
4. **Exploratory Data Analysis**: إحصاءات وصفية كاملة، توزيعات التكرار مع خيار تفكيك القيم المفصولة (`;`)، Group-by & Aggregation، الارتباطات (Pearson / Spearman)، وتحليل العلاقات (Numeric-Numeric / Cat-Numeric ANOVA / Cat-Cat Chi-Square).
5. **Visualization**: جميع الرسومات الـ 7 التفاعلية باستخدام **Plotly.js** (Histogram, Bar, Pie, Box, Scatter, Line, Correlation Heatmap) مع حفظ في التقرير وتحميل **PNG** و **HTML**.
6. **Data Preprocessing**: خط أنابيب ML غير تدميري (استبعاد الأعمدة المقترحة، تعويض القيم المفقودة، Label Encoding مع عرض الخريطة، One-Hot Encoding مع تحذير التعددية العالية، StandardScaler و MinMaxScaler).
7. **Export & Download**: تحميل البيانات المنظفة والمعالجة (`CSV` / `XLSX`)، تقرير **PDF** و **HTML** و **Markdown**، وصور الرسومات الفردية أو مضغوطة في **ZIP**.

## التشغيل (Windows / PowerShell)

```bash
git clone https://github.com/TheHollowKnight2/autodata-studio-flask.git
cd autodata-studio-flask
pip install -r requirements.txt
python app.py
```

ثم افتح المتصفح على: `http://localhost:5000`
