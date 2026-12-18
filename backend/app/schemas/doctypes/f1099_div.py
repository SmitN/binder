from app.models.enums import DocType
from app.schemas.doctypes._base import DocTypeSchema, FieldSpec, money, withholding

SCHEMA = DocTypeSchema(
    doc_type=DocType.FORM_1099_DIV,
    title="Form 1099-DIV",
    fields=(
        FieldSpec("payer_name", "PAYER'S name", "", "text", required=True),
        FieldSpec("payer_tin", "PAYER'S TIN", "", "tin", required=True),
        FieldSpec("recipient_tin", "RECIPIENT'S TIN", "", "tin", required=True),
        FieldSpec("recipient_name", "RECIPIENT'S name", "", "text"),
        money("ordinary_dividends", "1a", "Total ordinary dividends", required=True),
        money("qualified_dividends", "1b", "Qualified dividends"),
        money("capital_gain_distributions", "2a", "Total capital gain distr."),
        money("unrecaptured_1250_gain", "2b", "Unrecap. Sec. 1250 gain"),
        money("section_1202_gain", "2c", "Section 1202 gain"),
        money("collectibles_gain", "2d", "Collectibles (28%) gain"),
        money("section_897_ordinary", "2e", "Section 897 ordinary dividends"),
        money("section_897_capital_gain", "2f", "Section 897 capital gain"),
        money("nondividend_distributions", "3", "Nondividend distributions"),
        withholding("4"),
        money("section_199a_dividends", "5", "Section 199A dividends"),
        money("investment_expenses", "6", "Investment expenses"),
        money("foreign_tax_paid", "7", "Foreign tax paid"),
        money("cash_liquidation", "9", "Cash liquidation distributions"),
        money("noncash_liquidation", "10", "Noncash liquidation distributions"),
        money("exempt_interest_dividends", "12", "Exempt-interest dividends"),
        money("private_activity_bond_dividends", "13",
              "Specified private activity bond interest dividends"),
        FieldSpec("state", "State", "14", "state"),
        FieldSpec("state_id", "State identification no.", "15", "text"),
        money("state_tax_withheld", "16", "State tax withheld"),
    ),
)
