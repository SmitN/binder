from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_MISC,
    title="Form 1099-MISC",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        money("rents", "1", "Rents"),
        money("royalties", "2", "Royalties"),
        money("other_income", "3", "Other income"),
        withholding("4"),
        money("fishing_boat_proceeds", "5", "Fishing boat proceeds"),
        money("medical_payments", "6", "Medical and health care payments"),
        money("substitute_payments", "8", "Substitute payments in lieu of dividends or interest"),
        money("crop_insurance", "9", "Crop insurance proceeds"),
        money("attorney_proceeds", "10", "Gross proceeds paid to an attorney"),
        money("fish_purchased", "11", "Fish purchased for resale"),
        money("section_409a_deferrals", "12", "Section 409A deferrals"),
        money("golden_parachute", "14", "Excess golden parachute payments"),
        money("nqdc", "15", "Nonqualified deferred compensation"),
        money("state_tax_withheld", "16", "State tax withheld"),
        FieldSpec("state", "State/Payer's state no.", "17", "text"),
        money("state_income", "18", "State income"),
    ),
)
