from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_K,
    title="Form 1099-K",
    fields=(
        FieldSpec("payer_name", "FILER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "FILER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "PAYEE'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "PAYEE'S name", "", "text"),
        money("gross_amount", "1a",
              "Gross amount of payment card/third party network transactions", required=True),
        money("card_not_present", "1b", "Card not present transactions"),
        FieldSpec("merchant_category_code", "Merchant category code", "2", "code"),
        FieldSpec("payment_transactions", "Number of payment transactions", "3", "text"),
        withholding("4"),
        FieldSpec("state", "State", "6", "state"),
        FieldSpec("state_id", "State identification no.", "7", "text"),
        money("state_tax_withheld", "8", "State income tax withheld"),
    ),
)
