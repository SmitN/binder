from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1098_E,
    title="Form 1098-E",
    fields=(
        FieldSpec("payer_name", "RECIPIENT'S/LENDER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "BORROWER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "BORROWER'S name", "", "text"),
        money("student_loan_interest", "1", "Student loan interest received by lender",
              required=True),
        FieldSpec("excludes_origination_fees", "Box 1 does not include loan origination fees "
                  "and/or capitalized interest", "2", "bool"),
    ),
)
