from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_INT,
    title="Form 1099-INT",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        money("interest_income", "1", "Interest income", required=True),
        money("early_withdrawal_penalty", "2", "Early withdrawal penalty"),
        money("us_bond_interest", "3", "Interest on U.S. Savings Bonds and Treasury obligations"),
        withholding("4"),
        money("investment_expenses", "5", "Investment expenses"),
        money("foreign_tax_paid", "6", "Foreign tax paid"),
        money("tax_exempt_interest", "8", "Tax-exempt interest"),
        money("private_activity_bond_interest", "9", "Specified private activity bond interest"),
        money("market_discount", "10", "Market discount"),
        money("bond_premium", "11", "Bond premium"),
        money("bond_premium_treasury", "12", "Bond premium on Treasury obligations"),
        money("bond_premium_tax_exempt", "13", "Bond premium on tax-exempt bond"),
        FieldSpec("state", "State", "15", "state"),
        FieldSpec("state_id", "State identification no.", "16", "text"),
        money("state_tax_withheld", "17", "State tax withheld"),
    ),
)
