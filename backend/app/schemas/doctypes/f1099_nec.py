from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_NEC,
    title="Form 1099-NEC",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        money("nonemployee_compensation", "1", "Nonemployee compensation", required=True),
        FieldSpec("direct_sales", "Payer made direct sales totaling $5,000 or more", "2", "bool"),
        withholding("4"),
        money("state_tax_withheld", "5", "State tax withheld"),
        FieldSpec("state", "State/Payer's state no.", "6", "text"),
        money("state_income", "7", "State income"),
    ),
)
