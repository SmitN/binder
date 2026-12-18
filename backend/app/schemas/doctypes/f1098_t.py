from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1098_T,
    title="Form 1098-T",
    fields=(
        FieldSpec("payer_name", "FILER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "FILER'S employer identification no.", "", "ein", required=True),
        FieldSpec("recipient_tin", "STUDENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "STUDENT'S name", "", "text"),
        money("qualified_tuition", "1",
              "Payments received for qualified tuition and related expenses", required=True),
        money("prior_year_adjustments", "4", "Adjustments made for a prior year"),
        money("scholarships", "5", "Scholarships or grants"),
        money("prior_year_scholarship_adjustments", "6",
              "Adjustments to scholarships or grants for a prior year"),
        FieldSpec("next_year_academic_period", "Box 1 includes amounts for an academic period "
                  "beginning January-March of next year", "7", "bool"),
        FieldSpec("half_time_student", "At least half-time student", "8", "bool"),
        FieldSpec("graduate_student", "Graduate student", "9", "bool"),
        money("insurance_reimbursements", "10", "Ins. contract reimb./refund"),
    ),
)
