from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_G,
    title="Form 1099-G",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        money("unemployment_compensation", "1", "Unemployment compensation"),
        money("state_local_refunds", "2", "State or local income tax refunds, credits, or offsets"),
        FieldSpec("refund_tax_year", "Box 2 amount is for tax year", "3", "year"),
        withholding("4"),
        money("rtaa_payments", "5", "RTAA payments"),
        money("taxable_grants", "6", "Taxable grants"),
        money("agriculture_payments", "7", "Agriculture payments"),
        money("market_gain", "9", "Market gain"),
        FieldSpec("state", "State", "10a", "state"),
        FieldSpec("state_id", "State identification no.", "10b", "text"),
        money("state_tax_withheld", "11", "State income tax withheld"),
    ),
)
