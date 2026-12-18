from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money

# The payer is always the Social Security Administration, so there is no payer TIN.
SCHEMA = DocTypeSchema(
    doc_type=DocType.SSA_1099,
    title="Form SSA-1099",
    fields=(
        FieldSpec("recipient_name", "Name", "1", "text"),
        FieldSpec("recipient_tin", "Beneficiary's social security number", "2", "ssn",
                  required=True),
        money("benefits_paid", "3", "Benefits paid"),
        money("benefits_repaid", "4", "Benefits repaid to SSA"),
        # Net benefits is negative when repayments exceed benefits paid.
        money("net_benefits", "5", "Net benefits", required=True, allow_negative=True),
        money("federal_withholding", "6", "Voluntary federal income tax withheld"),
    ),
)
